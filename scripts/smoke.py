"""Executa as três amostras contra o Compose já inicializado."""

import argparse
import json
from time import monotonic, sleep
from uuid import uuid4

import httpx


def run_demo(base_url: str) -> list[dict[str, object]]:
    with httpx.Client(base_url=base_url, timeout=5) as client:
        client.get("/health/ready").raise_for_status()
        client.post("/api/v1/dev/session", json={"profile": "empresa-a"}).raise_for_status()
        csrf = client.cookies["di_csrf"]
        evidence: list[dict[str, object]] = []
        for key in ("regular", "displaced", "regional"):
            created = client.post(
                "/api/v1/analyses",
                json={"procedureId": "structural-profile", "fixtureKey": key},
                headers={"Idempotency-Key": str(uuid4()), "X-CSRF-Token": csrf},
            ).raise_for_status()
            job_id = created.json()["id"]
            url = f"/api/v1/analyses/{job_id}"
            deadline = monotonic() + 15
            while monotonic() < deadline:
                state = client.get(url).raise_for_status().json()
                if state["status"] == "completed":
                    result = client.get(url + "/results").raise_for_status().json()
                    evidence.append({"fixture": key, "execution": state, "result": result})
                    break
                if state["status"] in {"failed", "cancelled"}:
                    raise RuntimeError(f"Amostra {key} terminou em {state['status']}")
                sleep(0.15)
            else:
                raise TimeoutError(f"Amostra {key} não concluiu no prazo")
    return evidence


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8186")
    args = parser.parse_args()
    print(json.dumps(run_demo(args.base_url), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
