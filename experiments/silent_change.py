"""Експеримент 8, друга частина: чи помітить хтось зміну даних адміністратором централізованого варіанта.

Адміністратор бази замінює хеш виданого сертифіката на хеш підробки, а потім переписує старе рішення. 5 повторів.
"""
import httpx

from common import FORGED, ORIGINAL, ROOT, Server, database, reset_database, save, sha256, unique


def main() -> None:
    reset_database()
    rows = []
    with Server(8101, "service:app", ROOT / "experiments" / "centralized") as server, database() as db:
        http = httpx.Client(base_url=server.url, timeout=60)
        tokens = {role: http.post(f"/users/{role}").json() for role in ("institution", "holder", "employer")}
        as_ = lambda role: {"Authorization": f"Bearer {tokens[role]['token']}"}
        for repeat in range(5):
            original, forged = unique(ORIGINAL, repeat), unique(FORGED, repeat)
            certificate = http.post("/certificates", params={"holder": tokens["holder"]["id"], "digest": sha256(original)}, headers=as_("institution")).json()["id"]
            db.execute("UPDATE certificates SET sha256 = %s WHERE id = %s", (sha256(forged), certificate))
            check = http.post("/checks", params={"certificate": certificate}, headers=as_("employer")).json()["id"]
            http.post(f"/checks/{check}/consent", headers=as_("holder"))
            state = http.post(f"/checks/{check}/scan", headers=as_("employer"), files={"file": ("s.jpg", forged, "image/jpeg")}).json()["state"]
            db.execute("UPDATE checks SET state = 'suspicious', score = 0.99 WHERE id = %s", (check,))
            rewritten = http.get(f"/checks/{check}", headers=as_("employer")).json()["state"]
            rows.append({"forged_accepted_as": state, "history_rewritten_to": rewritten})
            print(rows[-1])
    save("silent-change", rows)


if __name__ == "__main__":
    main()
