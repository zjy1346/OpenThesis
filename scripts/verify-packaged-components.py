"""Invoke the exact frozen process with no host Python paths or network."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sidecar", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    executable = args.sidecar.resolve(strict=True)
    env = dict(os.environ)
    for key in ("PYTHONPATH", "PYTHONHOME", "OPENTHESIS_PYTHON"):
        env.pop(key, None)
    env["PATH"] = str(Path(env.get("SystemRoot", "C:/Windows")) / "System32")
    env["TEMP"] = env["TMP"] = str(args.output.resolve())
    result = subprocess.run([str(executable), "--check-runtime-components"],
        cwd=executable.parent, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    (args.output / "stderr.log").write_text(result.stderr, encoding="utf-8")
    if result.returncode:
        raise RuntimeError("PACKAGED_COMPONENT_CHECK_FAILED:" + str(result.returncode))
    proof = json.loads(result.stdout)
    assert proof["version"] == args.version and proof["passed"] and proof["network_calls"] == 0
    assert all(proof["checks"].values()) and proof["optional_formats"]["avif_registered"] is False
    proof["sidecar_sha256"] = hashlib.sha256(executable.read_bytes()).hexdigest()
    (args.output / "components-proof.json").write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"packaged_components": "PASS", "proof": str(args.output / "components-proof.json")}))


if __name__ == "__main__":
    main()
