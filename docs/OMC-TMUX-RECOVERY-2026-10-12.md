# DigitalOcean tmux startup timeout — October 12, 2026

`omc` failed while inspecting tmux panes. A separate `tmux list-sessions` also timed out. Linux kernel inspection showed the default tmux 3.4 server (PID 518319) blocked in `readv` on descriptor 17, `/dev/pts/4`. That descriptor had flags `02` instead of `04002`: `O_NONBLOCK` was missing. A stopped OMC attachment and its invoking shell shared that terminal. The exact operation that cleared the flag was not captured.

Recovery duplicated that specific open file description through a PID descriptor, restored `O_NONBLOCK`, and sent `SIGWINCH` to wake the read. The original pane query completed in 0.030 seconds. No server restart, socket deletion, pane termination, or session replacement was needed. The two live OMC sessions and their lead processes remained present; installed `omc --status` succeeded in `/root/somaNotes`.

The launcher now opens a fresh terminal input descriptor for each attachment. A `dup` would still share file flags, so it would not solve the problem. Inspection gives tmux null input because even query clients reset their input flags on exit. Inspection timeouts remain a refusal to launch or mutate runtime state, with an actionable diagnostic instead of a raw Python timeout.

This matches tmux 3.4's implementation: [client identification and exit](https://github.com/tmux/tmux/blob/3.4/client.c) duplicate stdin into the server and reset standard-stream flags on exit; [terminal startup](https://github.com/tmux/tmux/blob/3.4/tty.c) requires nonblocking input.

Validation uses a private tmux socket and a sleeping fixture, without model workers. It attaches through the real launcher helper, resets the invoking terminal's flags, sends input, checks that the server still answers and its pane remains live, then detaches. Separate regression checks cover descriptor cleanup and timeout refusal. Candidate publication and final host results are recorded below.

- Mac and DigitalOcean each passed 26 release tests, 49 launcher tests, and the real tmux attachment regression: 76 tests per host.
- Both installed `omc --check` and `omc --status` passed after publication. DigitalOcean status in `/root/somaNotes` took 0.852 seconds; the final pane listing took 0.004 seconds. Its existing OMC lead PIDs 2419301 and 2355068 remained live.
- Mac selected candidate: `20261012-111943-645527ab`. Its activation receipt preserved `omc-pair-daf49f2ab4-20261007-222948-5913bb`.
- DigitalOcean selected candidate: `20261012-112008-7247607e`. Its activation receipt preserved `omc-pair-1c05899680-20261012-002708-f1dc53` and `omc-pair-b2879beb4b-20261011-235805-bca6dc`.
- Frozen launcher and release-manager hashes match across hosts. Remote source backups are under `/root/.local/share/omc-pair/source-backups/tmux-attachment-20261012-111834`.

New `omc` invocations, including reattachments, use the repaired launcher. Existing lead/worker runtimes remain pinned. The interactive owner reattachment and a long-running production soak were not exercised; the real attachment test used an isolated fixture.
