use std::env;
use std::ffi::{CString, c_char, c_int, c_uint};
use std::fs;
use std::io::{self, BufRead, ErrorKind, Read, Write};
use std::os::unix::fs::MetadataExt;
use std::os::unix::net::UnixStream;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicI32, Ordering};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use serde_json::{Value, json};

pub const MAX_REQUEST_BYTES: usize = 98_304;

pub const CORE_MTIME_FILES: &[&str] = &[
    "companion_daemon.py",
    "local_mind.py",
    "agent_runtime.py",
    "context_policy.py",
    "thinking_router.py",
    "prompt_assembler.py",
    "permission_store.py",
    "run_store.py",
    "knowledge_index.py",
    "mcp_transport.py",
    "agent_tool_schemas.py",
    "domain_rag.py",
    "skill_store.py",
    "lmstudio_watchdog.py",
    "a2ui_actions.py",
    "a2ui_builder.py",
    "a2ui_validator.py",
    "desktop_control.py",
    "screen_context.py",
    "scheduler_store.py",
    "cdp_client.py",
    "mcp_client.py",
    "native_host_bridge.py",
    "alis_files_bridge.py",
    "shell_session.py",
    "zen_browser_bridge.py",
    "routine_store.py",
    "gamification_store.py",
    "swarm_store.py",
    "nexus_rag.py",
    "rag_store.py",
    "ambient_commentary.py",
    "tts_stream_player.py",
    "web_tools.py",
    "code_tools.py",
    "wardrobe_catalog.py",
    "process_scope.py",
    "viet_text.py",
    "agent_intent.py",
    "agent_clarification.py",
    "agent_swarm_orchestrator.py",
    "agent_turn_handlers.py",
    "user_profile_store.py",
];

#[cfg(not(all(target_os = "linux", target_arch = "x86_64")))]
compile_error!("daemon_client.rs raw glibc ABI bindings are Linux x86_64-only");

const SIGINT: c_int = 2;
const SIGTERM: c_int = 15;
const SEEK_SET: c_int = 0;

#[repr(C)]
struct GlibcSigAction {
    sa_handler: usize,
    sa_mask: [u64; 16],
    sa_flags: c_int,
    _pad: c_int,
    sa_restorer: usize,
}

unsafe extern "C" {
    fn getuid() -> u32;
    fn getppid() -> i32;
    fn kill(pid: i32, sig: c_int) -> c_int;
    fn memfd_create(name: *const c_char, flags: c_uint) -> c_int;
    fn write(fd: c_int, buf: *const u8, count: usize) -> isize;
    fn lseek(fd: c_int, offset: i64, whence: c_int) -> i64;
    fn dup2(oldfd: c_int, newfd: c_int) -> c_int;
    fn close(fd: c_int) -> c_int;
    fn sigaction(signum: c_int, act: *const GlibcSigAction, oldact: *mut GlibcSigAction) -> c_int;
}

static SIGNAL_RECEIVED: AtomicI32 = AtomicI32::new(0);

extern "C" fn handle_cancel_signal(signum: c_int) {
    SIGNAL_RECEIVED.store(signum, Ordering::SeqCst);
}

fn install_signal_handlers() -> Option<(GlibcSigAction, GlibcSigAction)> {
    SIGNAL_RECEIVED.store(0, Ordering::SeqCst);
    let act = GlibcSigAction {
        sa_handler: handle_cancel_signal as *const () as usize,
        sa_mask: [0u64; 16],
        sa_flags: 0, // No SA_RESTART so blocking socket reads return EINTR immediately
        _pad: 0,
        sa_restorer: 0,
    };
    let mut old_term = GlibcSigAction {
        sa_handler: 0,
        sa_mask: [0u64; 16],
        sa_flags: 0,
        _pad: 0,
        sa_restorer: 0,
    };
    let mut old_int = GlibcSigAction {
        sa_handler: 0,
        sa_mask: [0u64; 16],
        sa_flags: 0,
        _pad: 0,
        sa_restorer: 0,
    };
    unsafe {
        if sigaction(SIGTERM, &act, &mut old_term) != 0 {
            return None;
        }
        if sigaction(SIGINT, &act, &mut old_int) != 0 {
            let _ = sigaction(SIGTERM, &old_term, std::ptr::null_mut());
            return None;
        }
    }
    Some((old_term, old_int))
}

fn restore_signal_handlers(prev: Option<(GlibcSigAction, GlibcSigAction)>) {
    if let Some((old_term, old_int)) = prev {
        unsafe {
            let _ = sigaction(SIGTERM, &old_term, std::ptr::null_mut());
            let _ = sigaction(SIGINT, &old_int, std::ptr::null_mut());
        }
    }
}

pub fn resolve_socket_path() -> PathBuf {
    if let Ok(explicit) = env::var("ALIS_COMPANION_DAEMON_SOCK") {
        let trimmed = explicit.trim();
        if !trimmed.is_empty() {
            return PathBuf::from(trimmed);
        }
    }
    let uid = unsafe { getuid() };
    let base = match env::var("XDG_RUNTIME_DIR") {
        Ok(dir) if !dir.trim().is_empty() => PathBuf::from(dir.trim()),
        _ => {
            let home = env::var("HOME").unwrap_or_else(|_| "/tmp".to_string());
            PathBuf::from(home).join(".local/state/quickshell/user")
        }
    };
    base.join(format!("alis-companion-ai-{}.sock", uid))
}

pub fn compute_core_source_mtime(script_dir: &Path) -> i128 {
    let mut newest: i128 = 0;
    for fname in CORE_MTIME_FILES {
        if let Ok(meta) = fs::metadata(script_dir.join(fname)) {
            let ns = (meta.mtime() as i128) * 1_000_000_000 + (meta.mtime_nsec() as i128);
            if ns > newest {
                newest = ns;
            }
        }
    }
    newest
}

fn pid_is_alive(pid: i32) -> bool {
    let me = std::process::id() as i32;
    if pid <= 1 || pid == me {
        return false;
    }
    let rc = unsafe { kill(pid, 0) };
    if rc != 0 {
        let err = io::Error::last_os_error();
        if err.raw_os_error() != Some(1) {
            // Anything other than EPERM means dead/not found
            return false;
        }
    }
    if let Ok(stat_txt) = fs::read_to_string(format!("/proc/{}/stat", pid))
        && let Some(rp) = stat_txt.rfind(')')
    {
        let rest = stat_txt[rp + 1..].trim_start();
        if rest.starts_with('Z') {
            return false;
        }
    }
    true
}

fn resolve_live_parent_pid() -> Option<i32> {
    if let Ok(raw) = env::var("ALIS_PARENT_PID")
        && let Ok(candidate) = raw.trim().parse::<i32>()
        && pid_is_alive(candidate)
    {
        return Some(candidate);
    }
    let ppid = unsafe { getppid() };
    if pid_is_alive(ppid) {
        return Some(ppid);
    }
    None
}

fn resolve_script_dir(explicit: Option<&str>) -> PathBuf {
    if let Some(dir) = explicit.map(str::trim).filter(|s| !s.is_empty()) {
        return PathBuf::from(dir);
    }
    if let Ok(exe) = env::current_exe()
        && let Some(exe_dir) = exe.parent()
    {
        // Installed layout: <pkg>/native/bin/alis-companiond -> <pkg>/scripts/aqua
        if let Some(pkg) = exe_dir.parent().and_then(Path::parent) {
            let candidate = pkg.join("scripts/aqua");
            if candidate.is_dir() {
                return candidate;
            }
        }
        // Dev build layout: <repo>/native/target/release/alis-companiond -> <repo>/scripts/aqua
        if let Some(repo) = exe_dir
            .parent()
            .and_then(Path::parent)
            .and_then(Path::parent)
        {
            let candidate = repo.join("scripts/aqua");
            if candidate.is_dir() {
                return candidate;
            }
        }
    }
    PathBuf::from("scripts/aqua")
}

fn read_request_line<R: BufRead>(reader: &mut R) -> io::Result<Vec<u8>> {
    let mut buf = Vec::new();
    let mut limited = reader.take((MAX_REQUEST_BYTES + 1) as u64);
    limited.read_until(b'\n', &mut buf)?;
    Ok(buf)
}

fn rewind_stdin_with_memfd(raw: &[u8]) -> io::Result<()> {
    let name = CString::new("alis-companion-stdin").expect("valid CString");
    let fd = unsafe { memfd_create(name.as_ptr(), 0) };
    if fd < 0 {
        return Err(io::Error::last_os_error());
    }
    let mut written = 0usize;
    while written < raw.len() {
        let n = unsafe {
            write(
                fd,
                raw[written..].as_ptr(),
                raw.len() - written,
            )
        };
        if n < 0 {
            let err = io::Error::last_os_error();
            if err.kind() == ErrorKind::Interrupted {
                continue;
            }
            unsafe {
                close(fd);
            }
            return Err(err);
        }
        written += n as usize;
    }
    if unsafe { lseek(fd, 0, SEEK_SET) } < 0 {
        let err = io::Error::last_os_error();
        unsafe {
            close(fd);
        }
        return Err(err);
    }
    if unsafe { dup2(fd, 0) } < 0 {
        let err = io::Error::last_os_error();
        unsafe {
            close(fd);
        }
        return Err(err);
    }
    if fd != 0 {
        unsafe {
            close(fd);
        }
    }
    Ok(())
}

fn is_ambient_commentary_request(parsed: &Value) -> bool {
    parsed
        .get("action")
        .and_then(Value::as_str)
        .map(|s| s.trim() == "ambient_commentary")
        .unwrap_or(false)
}

fn is_non_keepalive_request(parsed: &Value) -> bool {
    let action = parsed
        .get("action")
        .and_then(Value::as_str)
        .map(str::trim)
        .unwrap_or("");
    if action == "ambient_commentary" {
        return true;
    }
    let op = parsed
        .get("op")
        .and_then(Value::as_str)
        .map(str::trim)
        .unwrap_or("");
    if action == "scheduler_action"
        && (op.eq_ignore_ascii_case("poll_due") || op.eq_ignore_ascii_case("list"))
    {
        return true;
    }
    if action == "agent_rules"
        && (op.eq_ignore_ascii_case("startup_grace")
            || op.eq_ignore_ascii_case("evaluate")
            || op.eq_ignore_ascii_case("list"))
    {
        return true;
    }
    if action == "gamification_action" && op.eq_ignore_ascii_case("status") {
        return true;
    }
    if action == "voice_action" && op.eq_ignore_ascii_case("status") {
        return true;
    }
    false
}

fn fallback_exec_script(
    raw: &[u8],
    script_path: &Path,
    host_root: Option<&str>,
    passthrough_args: &[String],
    spawn_daemon: bool,
    force_no_daemon: bool,
) -> i32 {
    let python = env::var("ALIS_COMPANION_PYTHON")
        .ok()
        .filter(|s| !s.trim().is_empty())
        .unwrap_or_else(|| "/usr/bin/python3".to_string());

    let mut cmd = Command::new(&python);
    cmd.arg(script_path);
    if spawn_daemon {
        if !passthrough_args.iter().any(|a| a == "--use-daemon") {
            cmd.arg("--use-daemon");
        }
        for arg in passthrough_args {
            cmd.arg(arg);
        }
    } else {
        for arg in passthrough_args {
            if arg != "--use-daemon" {
                cmd.arg(arg);
            }
        }
    }
    if force_no_daemon {
        cmd.env("ALIS_COMPANION_NO_DAEMON", "1");
    }
    if let Some(hr) = host_root.filter(|s| !s.trim().is_empty())
        && env::var_os("ALIS_ROOT").map(|v| v.is_empty()).unwrap_or(true)
    {
        cmd.env("ALIS_ROOT", hr);
    }
    if let Some(parent_pid) = resolve_live_parent_pid() {
        cmd.env("ALIS_PARENT_PID", parent_pid.to_string());
    } else {
        cmd.env_remove("ALIS_PARENT_PID");
    }

    if rewind_stdin_with_memfd(raw).is_ok() {
        // Replace current process image directly so ppid == qs is preserved.
        let err = cmd.exec();
        eprintln!("alis-companiond: exec fallback failed: {}", err);
        return 127;
    }

    // Defensive fallback if memfd_create is unavailable in a restricted sandbox.
    cmd.stdin(std::process::Stdio::piped());
    match cmd.spawn() {
        Ok(mut child) => {
            if let Some(mut stdin) = child.stdin.take() {
                let _ = stdin.write_all(raw);
            }
            child
                .wait()
                .ok()
                .and_then(|s| s.code())
                .unwrap_or(1)
        }
        Err(err) => {
            eprintln!("alis-companiond: spawn fallback failed: {}", err);
            127
        }
    }
}

fn fallback_exec_local_mind(
    raw: &[u8],
    script_dir: &Path,
    host_root: Option<&str>,
    passthrough_args: &[String],
) -> i32 {
    fallback_exec_script(
        raw,
        &script_dir.join("local_mind.py"),
        host_root,
        passthrough_args,
        true,
        false,
    )
}

fn fallback_exec_parsed(
    raw: &[u8],
    parsed: &Value,
    script_dir: &Path,
    host_root: Option<&str>,
    passthrough_args: &[String],
) -> i32 {
    if is_ambient_commentary_request(parsed) {
        let daemon_call = script_dir.join("daemon_call.py");
        if daemon_call.is_file() {
            return fallback_exec_script(
                raw,
                &daemon_call,
                host_root,
                passthrough_args,
                false,
                true,
            );
        }
        return fallback_exec_script(
            raw,
            &script_dir.join("local_mind.py"),
            host_root,
            passthrough_args,
            false,
            true,
        );
    }
    if is_non_keepalive_request(parsed) {
        return fallback_exec_script(
            raw,
            &script_dir.join("local_mind.py"),
            host_root,
            passthrough_args,
            false,
            false,
        );
    }
    fallback_exec_local_mind(raw, script_dir, host_root, passthrough_args)
}

fn send_cancel(sock_path: &Path, req_id: &str) {
    if let Ok(mut cs) = UnixStream::connect(sock_path) {
        let _ = cs.set_read_timeout(Some(Duration::from_millis(1500)));
        let _ = cs.set_write_timeout(Some(Duration::from_millis(1500)));
        let cancel_wire = format!(
            "{}\n",
            json!({
                "daemonOp": "cancel_request",
                "requestId": req_id,
                "reason": "cancelled_by_signal"
            })
        );
        let _ = cs.write_all(cancel_wire.as_bytes());
        let _ = cs.flush();
    }
}

enum SocketAttempt {
    Done(i32),
    Fallback,
}

fn handle_socket_line(
    line_bytes: &[u8],
    out: &mut impl Write,
    err_out: &mut impl Write,
) -> Option<SocketAttempt> {
    let line = String::from_utf8_lossy(line_bytes);
    let trimmed = line.trim();
    if trimmed.is_empty() {
        return None;
    }
    let Ok(msg) = serde_json::from_str::<Value>(trimmed) else {
        return None;
    };
    let obj = msg.as_object()?;
    if let Some(mtype) = obj.get("type").and_then(Value::as_str) {
        if mtype == "stderr" {
            if let Some(text) = obj.get("line").and_then(Value::as_str) {
                let _ = err_out.write_all(text.as_bytes());
                let _ = err_out.flush();
            }
            return None;
        }
        if mtype == "stdout" {
            if let Some(text) = obj.get("line").and_then(Value::as_str) {
                let _ = out.write_all(text.as_bytes());
                let _ = out.flush();
            }
            return None;
        }
        if mtype == "result"
            && let Some(payload) = obj.get("payload").filter(|v| v.is_object())
        {
            let err_code = payload
                .get("error")
                .and_then(|e| e.get("code"))
                .and_then(Value::as_str)
                .unwrap_or("");
            if err_code == "daemon_version_mismatch" {
                return Some(SocketAttempt::Fallback);
            }
            if let Ok(serialized) = serde_json::to_string(payload) {
                let _ = writeln!(out, "{}", serialized);
                let _ = out.flush();
            }
            return Some(SocketAttempt::Done(0));
        }
    }
    if obj.contains_key("ok") {
        let err_code = obj
            .get("error")
            .and_then(|e| e.get("code"))
            .and_then(Value::as_str)
            .unwrap_or("");
        if err_code == "daemon_version_mismatch" {
            return Some(SocketAttempt::Fallback);
        }
        if let Ok(serialized) = serde_json::to_string(&msg) {
            let _ = writeln!(out, "{}", serialized);
            let _ = out.flush();
        }
        return Some(SocketAttempt::Done(0));
    }
    None
}

const MAX_RESPONSE_LINE_BYTES: usize = 4 * 1024 * 1024;

fn emit_client_error(out: &mut impl Write, code: &str, message: &str) {
    let payload = json!({
        "ok": false,
        "error": {
            "code": code,
            "message": message
        }
    });
    if let Ok(serialized) = serde_json::to_string(&payload) {
        let _ = writeln!(out, "{}", serialized);
        let _ = out.flush();
    }
}

fn try_socket_call(
    sock_path: &Path,
    wire: &[u8],
    req_id: &str,
    out: &mut impl Write,
    err_out: &mut impl Write,
) -> SocketAttempt {
    try_socket_call_with_timeout(sock_path, wire, req_id, Duration::from_secs(240), out, err_out)
}

fn try_socket_call_with_timeout(
    sock_path: &Path,
    wire: &[u8],
    req_id: &str,
    total_timeout: Duration,
    out: &mut impl Write,
    err_out: &mut impl Write,
) -> SocketAttempt {
    let mut stream = match UnixStream::connect(sock_path) {
        Ok(s) => s,
        Err(_) => {
            let sig = SIGNAL_RECEIVED.load(Ordering::SeqCst);
            if sig != 0 {
                return SocketAttempt::Done(128 + sig);
            }
            return SocketAttempt::Fallback;
        }
    };
    // Use a 250ms read timeout with an overall deadline so even a signal
    // arriving in the narrow race window right before `read(2)` (or delivered to
    // a sibling thread in tests) is still observed promptly without busy-spinning.
    let read_slice = total_timeout.min(Duration::from_millis(250));
    let _ = stream.set_read_timeout(Some(read_slice));
    let _ = stream.set_write_timeout(Some(total_timeout));

    // Write directly without `write_all` so SIGTERM/SIGINT EINTR is observed promptly.
    let mut written = 0usize;
    while written < wire.len() {
        let sig = SIGNAL_RECEIVED.load(Ordering::SeqCst);
        if sig != 0 {
            send_cancel(sock_path, req_id);
            return SocketAttempt::Done(128 + sig);
        }
        match stream.write(&wire[written..]) {
            Ok(0) => {
                if written == 0 {
                    return SocketAttempt::Fallback;
                }
                emit_client_error(out, "daemon_eof", "Companion daemon closed connection during request write");
                return SocketAttempt::Done(0);
            }
            Ok(n) => written += n,
            Err(err) if err.kind() == ErrorKind::Interrupted => {
                let sig = SIGNAL_RECEIVED.load(Ordering::SeqCst);
                if sig != 0 {
                    send_cancel(sock_path, req_id);
                    return SocketAttempt::Done(128 + sig);
                }
            }
            Err(_) => {
                if written == 0 {
                    return SocketAttempt::Fallback;
                }
                emit_client_error(out, "daemon_eof", "Companion daemon write failed mid-request");
                return SocketAttempt::Done(0);
            }
        }
    }
    if stream.flush().is_err() {
        emit_client_error(out, "daemon_eof", "Companion daemon flush failed after request write");
        return SocketAttempt::Done(0);
    }
    let wrote_request = true;
    let mut saw_any_output = false;

    // Read directly from `UnixStream` (NOT `BufReader::read_line`, whose stdlib
    // `read_until` swallows and retries `EINTR` internally, breaking SIGTERM cancel).
    let mut pending: Vec<u8> = Vec::with_capacity(4096);
    let mut chunk = [0u8; 4096];
    let mut last_activity = Instant::now();
    loop {
        let sig = SIGNAL_RECEIVED.load(Ordering::SeqCst);
        if sig != 0 {
            send_cancel(sock_path, req_id);
            return SocketAttempt::Done(128 + sig);
        }
        match stream.read(&mut chunk) {
            Ok(0) => {
                if !pending.is_empty()
                    && let Some(res) = handle_socket_line(&pending, out, err_out)
                {
                    return res;
                }
                break;
            }
            Ok(n) => {
                last_activity = Instant::now();
                pending.extend_from_slice(&chunk[..n]);
                if pending.len() > MAX_RESPONSE_LINE_BYTES {
                    send_cancel(sock_path, req_id);
                    emit_client_error(
                        out,
                        "response_too_large",
                        "Companion daemon response line exceeded the 4 MiB limit",
                    );
                    return SocketAttempt::Done(0);
                }
                let mut start = 0usize;
                while let Some(rel_nl) = pending[start..].iter().position(|&b| b == b'\n') {
                    let end = start + rel_nl;
                    let line_slice = &pending[start..end];
                    if !line_slice.iter().all(|b| b.is_ascii_whitespace()) {
                        saw_any_output = true;
                    }
                    if let Some(res) = handle_socket_line(line_slice, out, err_out) {
                        return res;
                    }
                    start = end + 1;
                }
                if start > 0 {
                    pending.drain(..start);
                }
            }
            Err(err) if err.kind() == ErrorKind::Interrupted => {
                let sig = SIGNAL_RECEIVED.load(Ordering::SeqCst);
                if sig != 0 {
                    send_cancel(sock_path, req_id);
                    return SocketAttempt::Done(128 + sig);
                }
            }
            Err(err)
                if err.kind() == ErrorKind::WouldBlock || err.kind() == ErrorKind::TimedOut =>
            {
                let sig = SIGNAL_RECEIVED.load(Ordering::SeqCst);
                if sig != 0 {
                    send_cancel(sock_path, req_id);
                    return SocketAttempt::Done(128 + sig);
                }
                if last_activity.elapsed() >= total_timeout {
                    send_cancel(sock_path, req_id);
                    emit_client_error(
                        out,
                        "daemon_timeout",
                        "Companion daemon request timed out; cancelled in-flight request",
                    );
                    return SocketAttempt::Done(0);
                }
            }
            Err(_) => {
                if wrote_request {
                    send_cancel(sock_path, req_id);
                    emit_client_error(
                        out,
                        if saw_any_output {
                            "daemon_stream_interrupted"
                        } else {
                            "daemon_eof"
                        },
                        "Companion daemon disconnected before completing request",
                    );
                    return SocketAttempt::Done(0);
                }
                return SocketAttempt::Fallback;
            }
        }
    }
    if wrote_request {
        emit_client_error(
            out,
            if saw_any_output {
                "daemon_stream_interrupted"
            } else {
                "daemon_eof"
            },
            "Companion daemon closed stream before returning a final result",
        );
        return SocketAttempt::Done(0);
    }
    SocketAttempt::Fallback
}

pub fn run_cli(args: &[String]) -> i32 {
    let mut script_dir_arg: Option<String> = None;
    let mut host_root_arg: Option<String> = None;
    let mut passthrough_args: Vec<String> = Vec::new();

    let mut i = 0;
    while i < args.len() {
        let arg = &args[i];
        if arg == "--call-daemon" {
            i += 1;
            continue;
        }
        if arg == "--script-dir" {
            if i + 1 < args.len() {
                script_dir_arg = Some(args[i + 1].clone());
                i += 2;
                continue;
            }
            i += 1;
            continue;
        }
        if arg == "--host-root" && i + 1 < args.len() {
            host_root_arg = Some(args[i + 1].clone());
            passthrough_args.push(arg.clone());
            passthrough_args.push(args[i + 1].clone());
            i += 2;
            continue;
        }
        passthrough_args.push(arg.clone());
        i += 1;
    }

    let script_dir = resolve_script_dir(script_dir_arg.as_deref());
    let stdin = io::stdin();
    let mut stdin_lock = stdin.lock();
    let raw = match read_request_line(&mut stdin_lock) {
        Ok(bytes) => bytes,
        Err(_) => {
            return fallback_exec_local_mind(
                &[],
                &script_dir,
                host_root_arg.as_deref(),
                &passthrough_args,
            );
        }
    };
    drop(stdin_lock);

    if raw.len() > MAX_REQUEST_BYTES {
        println!(
            "{}",
            json!({
                "ok": false,
                "error": {
                    "code": "request_too_large",
                    "message": "Companion request exceeded the limit"
                }
            })
        );
        return 0;
    }

    let raw_trimmed = raw.iter().any(|b| !b.is_ascii_whitespace());
    if !raw_trimmed {
        return fallback_exec_local_mind(
            &raw,
            &script_dir,
            host_root_arg.as_deref(),
            &passthrough_args,
        );
    }

    let mut parsed: Value = match serde_json::from_slice::<Value>(&raw) {
        Ok(v) if v.is_object() => v,
        _ => {
            return fallback_exec_local_mind(
                &raw,
                &script_dir,
                host_root_arg.as_deref(),
                &passthrough_args,
            );
        }
    };

    if env::var("ALIS_COMPANION_NO_DAEMON").as_deref() == Ok("1") {
        return fallback_exec_parsed(
            &raw,
            &parsed,
            &script_dir,
            host_root_arg.as_deref(),
            &passthrough_args,
        );
    }

    let sock_path = resolve_socket_path();
    if !sock_path.exists() {
        return fallback_exec_parsed(
            &raw,
            &parsed,
            &script_dir,
            host_root_arg.as_deref(),
            &passthrough_args,
        );
    }

    let req_id = {
        let obj = parsed.as_object().expect("checked object");
        let existing = obj
            .get("requestId")
            .and_then(Value::as_str)
            .filter(|s| !s.trim().is_empty())
            .or_else(|| {
                obj.get("_aqua_request_id")
                    .and_then(Value::as_str)
                    .filter(|s| !s.trim().is_empty())
            });
        if let Some(id) = existing {
            id.trim().to_string()
        } else {
            let ms = SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map(|d| d.as_millis())
                .unwrap_or(0);
            format!("cli_{}_{}", ms, std::process::id())
        }
    };

    if let Some(obj) = parsed.as_object_mut() {
        obj.insert("requestId".to_string(), Value::String(req_id.clone()));
        obj.insert("_aqua_request_id".to_string(), Value::String(req_id.clone()));
        if let Some(ref hr) = host_root_arg
            && !hr.is_empty()
            && !obj.contains_key("_hostRoot")
        {
            obj.insert("_hostRoot".to_string(), Value::String(hr.clone()));
        }
        if !obj.contains_key("_expectedSourceMtime") {
            let mtime = compute_core_source_mtime(&script_dir);
            if let Ok(num) = i64::try_from(mtime) {
                obj.insert("_expectedSourceMtime".to_string(), json!(num));
            }
        }
    }

    let mut wire = match serde_json::to_vec(&parsed) {
        Ok(v) => v,
        Err(_) => {
            return fallback_exec_local_mind(
                &raw,
                &script_dir,
                host_root_arg.as_deref(),
                &passthrough_args,
            );
        }
    };
    wire.push(b'\n');

    if wire.len() > MAX_REQUEST_BYTES {
        println!(
            "{}",
            json!({
                "ok": false,
                "error": {
                    "code": "request_too_large",
                    "message": "Companion request exceeded the limit"
                }
            })
        );
        return 0;
    }

    let prev_sigs = install_signal_handlers();
    let stdout = io::stdout();
    let stderr = io::stderr();
    let mut out_lock = stdout.lock();
    let mut err_lock = stderr.lock();
    let attempt = try_socket_call(&sock_path, &wire, &req_id, &mut out_lock, &mut err_lock);
    drop(out_lock);
    drop(err_lock);
    restore_signal_handlers(prev_sigs);

    match attempt {
        SocketAttempt::Done(code) => code,
        SocketAttempt::Fallback => fallback_exec_parsed(
            &raw,
            &parsed,
            &script_dir,
            host_root_arg.as_deref(),
            &passthrough_args,
        ),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::BufReader;
    use std::os::unix::net::UnixListener;
    use std::sync::Mutex;

    static TEST_SIG_LOCK: Mutex<()> = Mutex::new(());

    #[test]
    fn test_try_socket_call_streams_and_returns_result() {
        let _guard = TEST_SIG_LOCK.lock().unwrap();
        SIGNAL_RECEIVED.store(0, Ordering::SeqCst);
        let dir = env::temp_dir().join(format!(
            "alis-companiond-dc-{}-{}",
            std::process::id(),
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir_all(&dir).unwrap();
        let sock = dir.join("test.sock");
        let listener = UnixListener::bind(&sock).unwrap();

        let server = std::thread::spawn(move || {
            let (mut conn, _) = listener.accept().unwrap();
            let mut br = BufReader::new(conn.try_clone().unwrap());
            let mut req_line = String::new();
            br.read_line(&mut req_line).unwrap();
            let req: Value = serde_json::from_str(req_line.trim()).unwrap();
            assert_eq!(req["action"], "status");
            writeln!(conn, "{}", json!({"type": "stderr", "line": "progress\n"})).unwrap();
            writeln!(
                conn,
                "{}",
                json!({"type": "result", "payload": {"ok": true, "pong": 42}})
            )
            .unwrap();
            conn.flush().unwrap();
        });

        let mut out = Vec::new();
        let mut err = Vec::new();
        let wire = b"{\"action\":\"status\",\"requestId\":\"r1\"}\n";
        let res = try_socket_call(&sock, wire, "r1", &mut out, &mut err);
        server.join().unwrap();
        let _ = fs::remove_dir_all(&dir);

        assert!(matches!(res, SocketAttempt::Done(0)));
        assert_eq!(String::from_utf8(err).unwrap(), "progress\n");
        let parsed: Value = serde_json::from_str(String::from_utf8(out).unwrap().trim()).unwrap();
        assert_eq!(parsed["ok"], true);
        assert_eq!(parsed["pong"], 42);
    }

    #[test]
    fn test_try_socket_call_version_mismatch_triggers_fallback() {
        let _guard = TEST_SIG_LOCK.lock().unwrap();
        SIGNAL_RECEIVED.store(0, Ordering::SeqCst);
        let dir = env::temp_dir().join(format!(
            "alis-companiond-dc-mm-{}-{}",
            std::process::id(),
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir_all(&dir).unwrap();
        let sock = dir.join("test.sock");
        let listener = UnixListener::bind(&sock).unwrap();

        let server = std::thread::spawn(move || {
            let (mut conn, _) = listener.accept().unwrap();
            let mut br = BufReader::new(conn.try_clone().unwrap());
            let mut req_line = String::new();
            br.read_line(&mut req_line).unwrap();
            writeln!(
                conn,
                "{}",
                json!({"type": "result", "payload": {"ok": false, "error": {"code": "daemon_version_mismatch"}}})
            )
            .unwrap();
            conn.flush().unwrap();
        });

        let mut out = Vec::new();
        let mut err = Vec::new();
        let wire = b"{\"action\":\"status\",\"requestId\":\"r2\"}\n";
        let res = try_socket_call(&sock, wire, "r2", &mut out, &mut err);
        server.join().unwrap();
        let _ = fs::remove_dir_all(&dir);

        assert!(matches!(res, SocketAttempt::Fallback));
        assert!(out.is_empty());
    }

    #[test]
    fn test_sigaction_struct_size_matches_glibc_x86_64() {
        assert_eq!(std::mem::size_of::<GlibcSigAction>(), 152);
    }

    #[test]
    fn test_try_socket_call_cancels_promptly_on_sigterm() {
        let _guard = TEST_SIG_LOCK.lock().unwrap();
        SIGNAL_RECEIVED.store(0, Ordering::SeqCst);
        let dir = env::temp_dir().join(format!(
            "alis-companiond-dc-sig-{}-{}",
            std::process::id(),
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir_all(&dir).unwrap();
        let sock = dir.join("test.sock");
        let listener = UnixListener::bind(&sock).unwrap();

        let (tx_ready, rx_ready) = std::sync::mpsc::channel::<()>();
        let server = std::thread::spawn(move || {
            let (conn1, _) = listener.accept().unwrap();
            let mut br = BufReader::new(conn1.try_clone().unwrap());
            let mut req_line = String::new();
            br.read_line(&mut req_line).unwrap();
            let _ = tx_ready.send(());
            // Hold conn1 open until cancel_request arrives on a second connection.
            let (conn2, _) = listener.accept().unwrap();
            let mut br2 = BufReader::new(conn2);
            let mut cancel_line = String::new();
            br2.read_line(&mut cancel_line).unwrap();
            drop(conn1);
            cancel_line
        });

        let pid = std::process::id() as i32;
        let killer = std::thread::spawn(move || {
            let _ = rx_ready.recv_timeout(Duration::from_secs(2));
            std::thread::sleep(Duration::from_millis(50));
            unsafe {
                kill(pid, SIGTERM);
            }
        });

        let prev = install_signal_handlers();
        let mut out = Vec::new();
        let mut err = Vec::new();
        let wire = b"{\"action\":\"status\",\"requestId\":\"cancel-test-1\"}\n";
        let res = try_socket_call(&sock, wire, "cancel-test-1", &mut out, &mut err);
        restore_signal_handlers(prev);
        SIGNAL_RECEIVED.store(0, Ordering::SeqCst);

        killer.join().unwrap();
        let cancel_line = server.join().unwrap();
        let _ = fs::remove_dir_all(&dir);

        assert!(matches!(res, SocketAttempt::Done(143)));
        let cancel_val: Value = serde_json::from_str(cancel_line.trim()).unwrap();
        assert_eq!(cancel_val["daemonOp"], "cancel_request");
        assert_eq!(cancel_val["requestId"], "cancel-test-1");
        assert_eq!(cancel_val["reason"], "cancelled_by_signal");
    }

    #[test]
    fn test_is_non_keepalive_request_matches_background_pollers() {
        assert!(is_ambient_commentary_request(&json!({"action": "ambient_commentary"})));
        assert!(is_non_keepalive_request(&json!({"action": "ambient_commentary"})));
        assert!(is_non_keepalive_request(&json!({"action": "scheduler_action", "op": "poll_due"})));
        assert!(is_non_keepalive_request(&json!({"action": "agent_rules", "op": "startup_grace"})));
        assert!(is_non_keepalive_request(&json!({"action": "agent_rules", "op": "evaluate"})));
        assert!(!is_non_keepalive_request(&json!({"action": "scheduler_action", "op": "create"})));
        assert!(!is_non_keepalive_request(&json!({"action": "agent_turn", "prompt": "hello"})));
        assert!(!is_non_keepalive_request(&json!({"action": "agent_status"})));
    }

    #[test]
    fn test_try_socket_call_timeout_cancels_without_fallback() {
        let _guard = TEST_SIG_LOCK.lock().unwrap();
        SIGNAL_RECEIVED.store(0, Ordering::SeqCst);
        let dir = env::temp_dir().join(format!(
            "alis-companiond-dc-to-{}-{}",
            std::process::id(),
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir_all(&dir).unwrap();
        let sock = dir.join("test.sock");
        let listener = UnixListener::bind(&sock).unwrap();

        let server = std::thread::spawn(move || {
            let (conn1, _) = listener.accept().unwrap();
            let mut br1 = BufReader::new(conn1.try_clone().unwrap());
            let mut req_line = String::new();
            br1.read_line(&mut req_line).unwrap();
            // Do not reply on conn1; wait for cancel_request on conn2.
            let (conn2, _) = listener.accept().unwrap();
            let mut br2 = BufReader::new(conn2);
            let mut cancel_line = String::new();
            br2.read_line(&mut cancel_line).unwrap();
            drop(conn1);
            cancel_line
        });

        let mut out = Vec::new();
        let mut err = Vec::new();
        let wire = b"{\"action\":\"agent_file_op\",\"requestId\":\"to-req-1\"}\n";
        let res = try_socket_call_with_timeout(
            &sock,
            wire,
            "to-req-1",
            Duration::from_millis(80),
            &mut out,
            &mut err,
        );
        let cancel_line = server.join().unwrap();
        let _ = fs::remove_dir_all(&dir);

        assert!(matches!(res, SocketAttempt::Done(0)));
        let parsed: Value = serde_json::from_str(String::from_utf8(out).unwrap().trim()).unwrap();
        assert_eq!(parsed["ok"], false);
        assert_eq!(parsed["error"]["code"], "daemon_timeout");
        let cancel_val: Value = serde_json::from_str(cancel_line.trim()).unwrap();
        assert_eq!(cancel_val["daemonOp"], "cancel_request");
        assert_eq!(cancel_val["requestId"], "to-req-1");
    }

    #[test]
    fn test_try_socket_call_midstream_eof_does_not_fallback() {
        let _guard = TEST_SIG_LOCK.lock().unwrap();
        SIGNAL_RECEIVED.store(0, Ordering::SeqCst);
        let dir = env::temp_dir().join(format!(
            "alis-companiond-dc-eof-{}-{}",
            std::process::id(),
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir_all(&dir).unwrap();
        let sock = dir.join("test.sock");
        let listener = UnixListener::bind(&sock).unwrap();

        let server = std::thread::spawn(move || {
            let (mut conn, _) = listener.accept().unwrap();
            let mut br = BufReader::new(conn.try_clone().unwrap());
            let mut req_line = String::new();
            br.read_line(&mut req_line).unwrap();
            writeln!(conn, "{}", json!({"type": "stderr", "line": "partial\n"})).unwrap();
            conn.flush().unwrap();
            // Drop without sending final result
        });

        let mut out = Vec::new();
        let mut err = Vec::new();
        let wire = b"{\"action\":\"agent_file_op\",\"requestId\":\"eof-req-1\"}\n";
        let res = try_socket_call(&sock, wire, "eof-req-1", &mut out, &mut err);
        server.join().unwrap();
        let _ = fs::remove_dir_all(&dir);

        assert!(matches!(res, SocketAttempt::Done(0)));
        assert_eq!(String::from_utf8(err).unwrap(), "partial\n");
        let parsed: Value = serde_json::from_str(String::from_utf8(out).unwrap().trim()).unwrap();
        assert_eq!(parsed["ok"], false);
        assert_eq!(parsed["error"]["code"], "daemon_stream_interrupted");
    }
}
