"""tryn logs — docker compose logs for one or more services."""

from __future__ import annotations

import typer

from cli.utils import docker as docker_utils


def register(app: typer.Typer) -> None:
    @app.command(name="logs", help="Tail logs for one or more services.")
    def logs(
        services: list[str] = typer.Argument(..., help="Service name(s) — e.g. tryn-gate, tryn-heal, postgres."),
        tail: int = typer.Option(100, "--tail", "-n", help="Lines to tail."),
        follow: bool = typer.Option(False, "--follow", "-f", help="Stream new logs as they arrive."),
        timeout: int = typer.Option(10, "--timeout", "-t", help="Seconds to wait for new logs (no -f)."),
    ) -> None:
        import subprocess
        import time

        args = ["docker", "compose", "-f", str(docker_utils.compose_file()), "logs"]
        if follow:
            args.append("--follow")
        else:
            args += ["--tail", str(tail)]
        args += list(services)

        if follow:
            try:
                subprocess.run(args, cwd=docker_utils.repo_root(), check=False)
            except KeyboardInterrupt:
                pass
        else:
            # For non-follow mode, use the timeout so we exit even if the
            # service is silent. The spec example expects 5 lines + return.
            end = time.time() + timeout
            proc = subprocess.Popen(
                args,
                cwd=docker_utils.repo_root(),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            try:
                while True:
                    line = proc.stdout.readline() if proc.stdout else ""
                    if not line:
                        if time.time() > end:
                            break
                        time.sleep(0.2)
                        continue
                    print(line, end="")
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
