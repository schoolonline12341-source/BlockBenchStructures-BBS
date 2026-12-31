//! `forge-core` binary: JSON-lines protocol on stdin/stdout, one request per
//! line, one response per line. This is the single Python<->Rust boundary
//! (subprocess with JSON stdin/stdout, per ARCHITECTURE.md).
//!
//! Requests:
//!   {"op":"version"}
//!   {"op":"load","data_b64":"..."}                 -> {"ok":true,"grid":{...}}
//!   {"op":"dumps","grid":{...},"format_version":2,"compression":0}
//!                                                   -> {"ok":true,"data_b64":"..."}
//!   {"op":"transform","grid":{...},"kind":"rot90"} -> {"ok":true,"grid":{...}}
//! Errors: {"ok":false,"error":{"code":..,"message":..}}

use forge_core::grid::Grid;
use forge_core::json::{self, Json};
use forge_core::{mcstructure, nbt};
use std::io::{BufRead, Write};

fn ok(v: Json) -> Json {
    Json::obj(vec![("ok", Json::Bool(true)), ("data", v)])
}
fn err(code: &str, message: &str) -> Json {
    Json::obj(vec![
        ("ok", Json::Bool(false)),
        (
            "error",
            Json::obj(vec![
                ("code", Json::Str(code.to_string())),
                ("message", Json::Str(message.to_string())),
            ]),
        ),
    ])
}

fn handle(req: &Json) -> Json {
    let op = req.get("op").and_then(|x| x.as_str()).unwrap_or("");
    match op {
        "version" => ok(Json::obj(vec![
            ("version", Json::Str(forge_core::VERSION.to_string())),
            ("zlib", Json::Str(forge_core::zlib::version())),
        ])),
        "load" => {
            let b64 = req.get("data_b64").and_then(|x| x.as_str()).unwrap_or("");
            match nbt::base64_decode(b64)
                .map_err(|e| e.to_string())
                .and_then(|bytes| mcstructure::loads(&bytes))
            {
                Ok(g) => ok(g.to_json()),
                Err(e) => err("load_failed", &e),
            }
        }
        "dumps" => match Grid::from_json(req.get("grid").unwrap_or(&Json::Null)) {
            Ok(g) => {
                let fmt = req
                    .get("format_version")
                    .and_then(|x| x.as_num())
                    .unwrap_or(2.0) as i32;
                let comp = req
                    .get("compression")
                    .and_then(|x| x.as_num())
                    .unwrap_or(0.0) as i32;
                let inc_sec = req
                    .get("include_secondary")
                    .and_then(|x| x.as_bool())
                    .unwrap_or(true);
                match mcstructure::dumps_opts(&g, fmt, comp, inc_sec) {
                    Ok(bytes) => ok(Json::obj(vec![(
                        "data_b64",
                        Json::Str(nbt::base64_encode(&bytes)),
                    )])),
                    Err(e) => err("dumps_failed", &e),
                }
            }
            Err(e) => err("bad_grid", &e),
        },
        "transform" => {
            let kind = req.get("kind").and_then(|x| x.as_str()).unwrap_or("rot90");
            match Grid::from_json(req.get("grid").unwrap_or(&Json::Null)) {
                Ok(g) => match g.transformed(kind) {
                    Ok(t) => ok(t.to_json()),
                    Err(e) => err("transform_failed", &e),
                },
                Err(e) => err("bad_grid", &e),
            }
        }
        _ => err("unknown_op", &format!("unknown op {op:?}")),
    }
}

fn main() {
    let stdin = std::io::stdin();
    let stdout = std::io::stdout();
    let mut out = stdout.lock();
    for line in stdin.lock().lines() {
        let line = match line {
            Ok(l) => l,
            Err(_) => break,
        };
        let line = line.trim();
        if line.is_empty() {
            continue;
        }
        let resp = match json::parse(line) {
            Ok(req) => handle(&req),
            Err(e) => err("parse_error", &e),
        };
        let _ = writeln!(out, "{}", json::to_string(&resp));
        let _ = out.flush();
    }
}
