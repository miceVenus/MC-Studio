import json
import tempfile
import unittest
from pathlib import Path

from battlestudio.cli import run
from battlestudio.damage import IMPALING, analyze


def rows(passed):
    n = 20.5 if passed else 8
    values = [
        (
            "attack.begin",
            {
                "amount": n,
                "inWater": True,
                "sensitiveToImpaling": passed,
                "weapon": {"id": "minecraft:trident", "enchantments": {IMPALING: 5}},
                "enchantment": {
                    "base": 8,
                    "after": n,
                    "effects": [
                        {
                            "id": IMPALING,
                            "level": 5,
                            "before": 8,
                            "after": n,
                            "conditions": [passed],
                        }
                    ],
                },
            },
        ),
        ("incoming", {"amount": n, "modified": n, "cancelled": False}),
        (
            "damage",
            {
                "amount": n,
                "lost": n,
                "hpBefore": 50,
                "hp": 50 - n,
                "reductions": {"armor": 0},
            },
        ),
        ("attack.end", {"accepted": True, "netLost": n, "alive": True, "hp": 50 - n}),
    ]
    return [
        {
            "data": dict(data, attackId=142),
            "tick": 20,
            "actor": "guard",
            "uuid": "a",
            "seq": i,
            "event": e,
        }
        for i, (e, data) in enumerate(values, 1)
    ]


class DamageTests(unittest.TestCase):
    def test_report(self):
        hit = analyze(rows(False))[0]
        self.assertFalse(hit["impalingCondition"])
        self.assertEqual(hit["final"], 8)
        self.assertIn("sensitive_to_impaling", hit["notes"][1])
        self.assertIsNone(hit["modifierSource"])

    def test_no_joins(self):
        old = rows(False)[2]
        old["data"].pop("attackId")
        hit = analyze([old])[0]
        self.assertIsNone(hit["base"])
        self.assertIsNone(hit["impalingCondition"])
        a = rows(False)
        b = rows(True)
        for row in b:
            row["data"]["attackId"] = 143
        attacks = analyze([a[0], *b, *a[1:]])
        self.assertEqual([e["hpLost"] for e in attacks], [8, 20.5])

    def test_cancel(self):
        a = rows(False)
        a[1]["data"]["cancelled"] = True
        a[3]["data"].update(accepted=False, netLost=0)
        hit = analyze([a[0], a[1], a[3]])[0]
        self.assertIsNone(hit["final"])
        self.assertEqual(hit["netLost"], 0)

    def test_diff(self):
        with tempfile.TemporaryDirectory() as folder:
            args = []
            for passed in (False, True):
                file = Path(folder) / (str(passed) + ".jsonl")
                file.write_text(
                    "".join(json.dumps(row) + "\n" for row in rows(passed)),
                    encoding="utf8",
                )
                args.append(str(file))
            result = run(
                [
                    "damage",
                    "diff",
                    *args,
                    "--id",
                    "142",
                    "--expect",
                    "hpLost=20.5",
                    "--expect",
                    "impalingCondition=true",
                ]
            )
            self.assertTrue(result["ok"])
            self.assertEqual(
                result["differences"]["final"], {"before": 8, "after": 20.5}
            )
            self.assertFalse(
                run(["damage", "inspect", args[0], "--expect", "final=20.5"])["ok"]
            )
