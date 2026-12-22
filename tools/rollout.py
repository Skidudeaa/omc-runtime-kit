"""Stage the same verified OMC release on the Mac and DigitalOcean, then activate."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile


REMOTE = "digitalocean"
DEPLOY = Path.home() / ".local/share/omc-deploy"
HELPER = "tools/rollout.py"
CATALOG = "checksums.json"
BASELINE = "config/rollout-base.json"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def path_at(root, name):
    p = PurePosixPath(name)
    if p.is_absolute() or not p.parts or ".." in p.parts or ".git" in p.parts or str(p) != name:
        raise ValueError(f"Unsafe release path {name!r}")
    here = root
    for part in p.parts:
        here /= part
        if here.is_symlink():
            raise ValueError(f"Release path contains a symlink: {here}")
    return here


def release_index(data):
    items = json.loads(data)
    if not isinstance(items, dict) or HELPER not in items or CATALOG in items:
        raise ValueError("Missing or invalid release checksum index")
    for name, sha in items.items():
        if not isinstance(name, str) or not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{64}", sha):
            raise ValueError("Invalid release checksum entry")
    return {**items, CATALOG: digest(data)}


def verify(root, index):
    for name, sha in index.items():
        p = path_at(root, name)
        if not p.is_file() or digest(p.read_bytes()) != sha:
            raise ValueError(f"Release bytes differ: {p}")


def pack(root, archive):
    data = (root / CATALOG).read_bytes()
    index = release_index(data)
    verify(root, index)
    with tarfile.open(archive, "w:gz") as stream:
        for name in sorted(index):
            stream.add(path_at(root, name), arcname=name, recursive=False)
    return digest(data)


def extract(archive, state, key):
    if not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("Invalid release identifier")
    sources = state / "sources"
    sources.mkdir(parents=True, exist_ok=True)
    dest = sources / key
    with tarfile.open(archive) as stream:
        members = stream.getmembers()
        if not all(m.isfile() for m in members):
            raise ValueError("Unexpected non-file archive member")
        catalog = stream.extractfile(CATALOG).read()
        if digest(catalog) != key:
            raise ValueError("Transferred release has a different checksum index")
        index = release_index(catalog)
        if len(members) != len(index) or {m.name for m in members} != set(index):
            raise ValueError("Archive members differ from the verified release")
        if dest.is_symlink():
            raise ValueError(f"Unexpected release directory symlink: {dest}")
        if dest.exists():
            verify(dest, index)
            return dest, index
        with tempfile.TemporaryDirectory(dir=sources) as temp:
            tree = Path(temp) / "source"
            tree.mkdir()
            for m in members:
                p = path_at(tree, m.name)
                data = stream.extractfile(m).read()
                if digest(data) != index[m.name]:
                    raise ValueError(f"Transferred bytes differ: {m.name}")
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)
                p.chmod(0o755 if m.mode & 0o111 else 0o644)
            tree.rename(dest)
    return dest, index


def command(argv, *, cwd=None, capture=False, check=True):
    return subprocess.run([str(s) for s in argv], cwd=cwd, check=check, text=True,
                          stdout=subprocess.PIPE if capture else None)


def prior_release(source, repo):
    """The checkout's imported catalog names its one eligible predecessor."""
    catalog = path_at(repo, CATALOG)
    if not catalog.is_file():
        return None
    data = catalog.read_bytes()
    previous = path_at(source.parent, digest(data))
    if previous == source or not previous.is_dir():
        return None
    previous_index = release_index(data)
    verify(previous, previous_index)
    return previous, previous_index


def file_state(path):
    if not path.exists():
        return None
    if not path.is_file():
        raise ValueError(f"Canonical path is not a regular file: {path}")
    return digest(path.read_bytes()), stat.S_IMODE(path.stat().st_mode)


def changed_from_base(repo, base, head, paths, trusted):
    """Conservatively compare committed paths and the exact regular-file preimages."""
    if not paths:
        return set()
    git = ["git", "--literal-pathspecs"]
    committed = command([*git, "diff", "--no-ext-diff", "--no-renames", "--name-only", "-z",
                         base, head, "--", *paths], cwd=repo, capture=True)
    conflicts = set(filter(None, committed.stdout.split("\0")))
    paths = {name: state for name, state in paths.items() if name not in trusted}
    if not paths:
        return conflicts
    listing = command([*git, "ls-tree", "-rz", base, "--", *paths], cwd=repo, capture=True)
    blobs = {}
    for record in filter(None, listing.stdout.split("\0")):
        metadata, name = record.split("\t", 1)
        mode, _, oid = metadata.split()
        blobs[name] = (oid, {"100644": 0o644, "100755": 0o755}.get(mode))
    present = [name for name, state in paths.items() if state is not None]
    live = {}
    if present:
        hashes = command([*git, "hash-object", "--no-filters", "--", *present], cwd=repo, capture=True)
        live = {name: (oid, paths[name][1]) for name, oid in zip(present, hashes.stdout.splitlines())}
    return conflicts | {name for name in paths if live.get(name) != blobs.get(name)}


def canonical_import(source, index, repo, base, head):
    if Path(command(["git", "rev-parse", "--show-toplevel"], cwd=repo, capture=True).stdout.strip()).resolve() != repo:
        raise ValueError(f"Canonical source is not a Git checkout: {repo}")
    changed = {}
    for name, sha in index.items():
        target = path_at(repo, name)
        before = file_state(target)
        wanted_executable = bool((source / name).stat().st_mode & 0o111)
        if before is None or before[0] != sha or bool(before[1] & 0o111) != wanted_executable:
            changed[name] = before
    if not changed:
        return
    result = command(["git", "--no-optional-locks", "--literal-pathspecs", "status", "--porcelain=v1", "-z", "--no-renames",
                      "--untracked-files=all", "--ignored=matching", "--", *changed], cwd=repo, capture=True)
    records = [record for record in result.stdout.split("\0") if record]
    previous = prior_release(source, repo)
    # Git has no deletion status for new, unstaged files from the old import.
    conflicts = {name for name, before in changed.items()
                 if previous and name in previous[1] and before is None}
    trusted = set()
    for record in records:
        status, name = record[:2], record[3:]
        # The old importer left its postimages unstaged in the canonical checkout.
        # Staged, deleted, ignored or owner-modified paths keep their original guard.
        if previous and status in {" M", "??"} and name in previous[1]:
            cached_path = path_at(previous[0], name)
            if changed.get(name) == (previous[1][name], stat.S_IMODE(cached_path.stat().st_mode)):
                trusted.add(name)
                continue
        conflicts.add(name)
    conflicts.update(changed_from_base(repo, base, head, changed, trusted))
    if conflicts:
        raise ValueError("Preserved conflicting local changes in " + str(repo) + ": " + ", ".join(sorted(conflicts)))
    # Check for intervening edits again before each replacement. Earlier completed files
    # already equal the release and are skipped if a transfer is interrupted and retried.
    for name, before in changed.items():
        target = path_at(repo, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
            staged = Path(f.name)
        try:
            shutil.copy2(source / name, staged)
            if command(["git", "rev-parse", "HEAD"], cwd=repo, capture=True).stdout.strip() != head:
                raise ValueError("Destination HEAD changed during import")
            if file_state(path_at(repo, name)) != before:
                raise ValueError(f"Concurrent edit preserved: {target}")
            os.replace(staged, target)
        finally:
            staged.unlink(missing_ok=True)
    verify(repo, index)


def host_path():
    h = Path.home()
    # The existing managed npm installation identifies the correct Node prefix even
    # in a noninteractive SSH session with no nvm shell initialization.
    lock = json.loads((h / ".config/claude-omc/runtime-lock.json").read_text())
    npm = Path(lock["paths"]["omc_package"])
    paths = [str(h / ".local/bin"), str(npm.parents[2] / "bin"), str(h / ".bun/bin"),
             "/opt/homebrew/bin", "/usr/local/bin", os.environ.get("PATH", "")]
    os.environ["PATH"] = os.pathsep.join(paths)
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    return h


def stage(repo, source, index, record, base, head):
    # Source globs also include new runtime or mod files. Refuse to package a
    # host-only runtime addition. Unrelated work can stay in the same checkout.
    sys.path.insert(0, str(source / "workflow"))
    from candidate_source import source_identity
    expected = source_identity(source)
    from candidate_source import source_paths
    extra = {str(p.relative_to(repo)) for p in source_paths(repo)} - set(expected)
    if extra:
        raise ValueError("Preserved extra runtime inputs in canonical checkout: " + ", ".join(sorted(extra)))
    canonical_import(source, index, repo, base, head)
    if source_identity(repo) != expected:
        raise ValueError("Canonical source changed during import")
    command([sys.executable, "kit.py", "verify"], cwd=repo)
    if sys.platform == "linux":
        sys.path.insert(0, str(source / "runtime"))
        import linux_worker
        home = Path.home()
        paths = json.loads((home / ".config/claude-omc/runtime-lock.json").read_bytes())["paths"]
        try:
            worker = linux_worker.prepare(home, Path(paths["codex_npm"]), repo)
            print(f"Linux Astra worker catalog verified: {worker}", flush=True)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
            # The rest of OMC and the independent Neon admission can still run.
            print(f"Linux Astra preparation incomplete: {error}. Restore subscription or registry access "
                  "and re-run the rollout to retry.", file=sys.stderr, flush=True)
    builder = [sys.executable, "workflow/build_candidate.py"]
    if record.exists():
        manifest = Path(record.read_text().strip())
        if manifest.is_file():
            import launcher
            launcher.KIT = repo
            try:
                launcher.verify_candidate(json.loads(manifest.read_bytes()), require_current_source=True)
            except (OSError, ValueError, KeyError) as error:
                print(f"Staged candidate needs rebuilding: {error}", flush=True)
            else:
                return
    print(f"Building and testing the immutable runtime in {repo}", flush=True)
    with subprocess.Popen([*builder, "--stage-only"], cwd=repo, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True) as child:
        manifest = None
        for line in child.stdout:
            print(line, end="", flush=True)
            if line.startswith("manifest: "):
                manifest = Path(line.removeprefix("manifest: ").strip())
        if child.wait() or manifest is None or not manifest.is_file():
            raise ValueError(f"The full candidate build did not qualify for activation on {repo}")
    record.write_text(str(manifest) + "\n")


def installed_checks(repo, label):
    cli = Path.home() / ".local/bin/omc"
    failed = 0
    for bit, model in [(1, "astra"), (2, "neon"), (4, "opus")]:
        try:
            if model == "neon" and not shutil.which("agy"):
                with tempfile.TemporaryDirectory() as d:
                    script = Path(d) / "install-antigravity.sh"
                    command(["curl", "--fail", "--location", "--proto", "=https", "--proto-redir", "=https",
                             "--output", script, "https://antigravity.google/cli/install.sh"])
                    command(["bash", script], cwd=d)
            command([cli, "--worker-model", model, "--check"], cwd=repo)
            print(f"{label}: {model} admission passed", flush=True)
        except (OSError, subprocess.CalledProcessError) as error:
            failed |= bit
            print(f"{label}: {model} admission incomplete ({error})", file=sys.stderr)
            if model == "neon":
                signin = "ssh -t digitalocean '~/.local/bin/agy'" if label == "droplet" else "agy"
                print(f"For Google login run {signin} in a terminal. Open the sign-in URL in your "
                      "browser and paste the code back in the same terminal. Select the Ultra account "
                      "and keep AI Credit Overages disabled.", file=sys.stderr)
    return 20 + failed if failed else 0


def host(action, archive, key, label, expected_repo, expected_head, base):
    h = host_path()
    DEPLOY.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (DEPLOY / "rollout.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        layout = json.loads((h / ".local/share/omc-runtime-kit/layout.json").read_text())
        repo = Path(layout["canonical_source"]).resolve(strict=True)
        if repo != Path(expected_repo).resolve(strict=True) or (label == "droplet" and repo != Path("/root/omc")):
            raise ValueError(f"Unexpected canonical OMC checkout: {repo}")
        now = command(["git", "rev-parse", "HEAD"], cwd=repo, capture=True).stdout.strip()
        if now != expected_head:
            raise ValueError(f"HEAD changed during deployment on {label}; leaving the checkout alone")
        if command(["git", "merge-base", "--is-ancestor", base, now], cwd=repo, check=False).returncode:
            raise ValueError(f"Unproven rollout base {base} for checkout {now} on {label}")
        source, index = extract(archive, DEPLOY, key)
        record = source.parent.parent / ("candidate-" + key)
        if action == "stage":
            stage(repo, source, index, record, base, now)
            return
        if action != "activate":
            raise ValueError("Unknown host operation")
        verify(repo, index)
        manifest = Path(record.read_text().strip())
        active = h / ".local/share/omc-pair/candidate.json"
        new_candidate = not active.is_file() or json.loads(active.read_bytes())["root"] != json.loads(manifest.read_bytes())["root"]
        worker_changed = False
        if sys.platform == "linux":
            sys.path.insert(0, str(source / "runtime"))
            import linux_worker
            paths = json.loads((h / ".config/claude-omc/runtime-lock.json").read_bytes())["paths"]
            worker_changed = linux_worker.selected(h, Path(paths["codex_npm"])) != Path(paths["codex_worker"])
        # A session-safe candidate publication can precede the shared role update.
        role = json.loads((h / ".config/claude-omc/runtime-lock.json").read_bytes())["config"]["roles"]["orchestrator"]
        desired_role = json.loads((repo / "config/pinned-runtime.json").read_bytes())["config"]["roles"]["orchestrator"]
        if new_candidate or worker_changed or role != desired_role:
            result = command([sys.executable, "kit.py", "install", "--project", repo], cwd=repo, capture=True)
            transaction = json.loads(result.stdout)["transaction"]
            print(f"Shared installation applied on {label}. Recovery transaction: {transaction}", flush=True)
            try:
                if new_candidate:
                    command([sys.executable, "workflow/build_candidate.py", "--activate-staged", manifest], cwd=repo)
            except subprocess.CalledProcessError:
                # Candidate selection can succeed before a subsequent retention step fails.
                if not active.is_file() or json.loads(active.read_bytes())["root"] != json.loads(manifest.read_bytes())["root"]:
                    command([sys.executable, "kit.py", "rollback", "--transaction", transaction], cwd=repo)
                raise
        return installed_checks(repo, label)


def remote_command(args, **kwargs):
    # A login shell loads the SSH user's normal toolchain before host_path pins it.
    return subprocess.run(["ssh", REMOTE, "bash -lc " + shlex.quote(shlex.join(args))], check=True, **kwargs)


def commit_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", value):
        raise ValueError("Invalid deployment commit identifier")
    return value


def release_base(root, bundle):
    head = command(["git", "rev-parse", "HEAD"], cwd=root, capture=True).stdout.strip()
    if BASELINE not in bundle.getnames():
        return head
    reviewed = commit_id(json.load(bundle.extractfile(BASELINE))["commit"])
    for first, last in [(reviewed, head), (head, reviewed)]:
        if command(["git", "merge-base", "--is-ancestor", first, last], cwd=root, check=False).returncode == 0:
            return last
    raise ValueError(f"Reviewed release base {reviewed} is unavailable or diverges from Mac HEAD {head}")


def common_revision(root, source_commit, destination_history):
    # The destination may own commits that the source repository has never fetched.
    remote = [commit_id(x) for x in destination_history.splitlines()]
    local = set(command(["git", "rev-list", source_commit], cwd=root, capture=True).stdout.splitlines())
    for revision in remote:
        if revision in local:
            return remote[0], revision
    raise ValueError("No proven common Git history for the release and destination")


def deploy_host(label, root, archive, key, bootstrap, source_commit):
    phase = "preflight"
    destination = None
    try:
        if label == "mac":
            repo = str(root)
            history = command(["git", "rev-list", "--topo-order", "HEAD"], cwd=root, capture=True)
        else:
            repo = "/root/omc"
            history = remote_command(["git", "-C", repo, "rev-list", "--topo-order", "HEAD"],
                                     capture_output=True, text=True)
        head, base = common_revision(root, source_commit, history.stdout)
        if label == "droplet":
            tmp = remote_command(["mktemp", "/tmp/omc-rollout.XXXXXXXXXX"], capture_output=True, text=True)
            if not re.fullmatch(r"/tmp/omc-rollout\.[a-zA-Z0-9]+", tmp.stdout.strip()):
                raise ValueError("Unexpected SSH temporary archive path")
            destination = tmp.stdout.strip()
            command(["scp", str(archive), REMOTE + ":" + destination])
        for phase in ["stage", "activate"]:
            print(f"OMC {phase} on {label}", flush=True)
            args = [phase, str(destination or archive), key, label, repo, head, base]
            if label == "mac":
                command([sys.executable, __file__, *args])
            else:
                remote_command(["python3", "-", *args], input=bootstrap)
        return True, "activated; Astra, Neon and Opus admission passed"
    except subprocess.CalledProcessError as error:
        if phase == "activate" and error.returncode in range(21, 28):
            mask = error.returncode - 20
            return False, f"activated; Astra {'pending' if mask & 1 else 'ready'}, Neon {'pending' if mask & 2 else 'ready'}, Opus {'pending' if mask & 4 else 'ready'}"
        return False, f"{phase} failed ({error})"
    except (OSError, ValueError) as error:
        return False, f"{phase} failed ({error})"
    finally:
        if destination:
            try:
                remote_command(["rm", "-f", "--", destination])
            except (OSError, subprocess.CalledProcessError):
                print(f"Droplet temporary release remains at {destination}", file=sys.stderr)


def both():
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "runtime"))
    sys.path.insert(0, str(root / "tools"))
    import release_manager

    all_ready = True
    with tempfile.TemporaryDirectory(prefix="omc-release-") as d:
        archive = Path(d) / "omc.tar.gz"
        key = pack(root, archive)
        with tarfile.open(archive) as bundle:
            bootstrap = bundle.extractfile(HELPER).read()
            source_commit = release_base(root, bundle)
            from rollout_checkout import align_mac_checkout
            print(align_mac_checkout(root, bundle), flush=True)
        with ThreadPoolExecutor(max_workers=2) as pool:
            hosts = {pool.submit(deploy_host, h, root, archive, key, bootstrap, source_commit): h
                     for h in ["mac", "droplet"]}
            for finished in as_completed(hosts):
                host = hosts[finished]
                ready, state = finished.result()
                print(f"{host}: {state}", flush=True)
                all_ready = all_ready and ready
                receipt = {"host": host, "release": key, "ready": ready, "result": state,
                           "finished_at": release_manager.now()}
                try:
                    release_manager.atomic_file(DEPLOY / "results" / key / (host + ".json"),
                                                release_manager.encoded(receipt), 0o600)
                except OSError as error:
                    print(f"Could not save {host} rollout result: {error}", file=sys.stderr)
    return int(not all_ready)


if __name__ == "__main__":
    try:
        if len(sys.argv) == 1:
            sys.exit(both())
        if len(sys.argv) == 8 and sys.argv[1] in {"stage", "activate"}:
            sys.exit(host(sys.argv[1], Path(sys.argv[2]), *sys.argv[3:]) or 0)
        raise ValueError("Run deploy-mac-and-droplet.command without arguments")
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
