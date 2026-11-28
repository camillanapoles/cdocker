"""Unit tests for yaml_lite parser and .env interpolation."""

import tempfile
import unittest
from pathlib import Path

from cdocker.yaml_lite import interpolate_env, load_dotenv, parse_yaml


class TestYamlLite(unittest.TestCase):
    def test_parse_compose_structure(self) -> None:
        doc = parse_yaml(
            """
services:
  web:
    image: nginx:alpine
    ports:
      - "8080:80"
    environment:
      APP_ENV: production
      DEBUG: false
    depends_on:
      - db
    command: ["sh", "-c", "echo hi"]
  db:
    image: postgres:16
    volumes:
      - pgdata:/var/lib/postgresql/data
volumes:
  pgdata:
"""
        )
        self.assertEqual(doc["services"]["web"]["image"], "nginx:alpine")
        self.assertEqual(doc["services"]["web"]["ports"], ["8080:80"])
        self.assertEqual(doc["services"]["web"]["environment"]["DEBUG"], False)
        self.assertEqual(doc["services"]["web"]["depends_on"], ["db"])
        self.assertEqual(doc["services"]["web"]["command"], ["sh", "-c", "echo hi"])
        self.assertIn("pgdata", doc["volumes"])

    def test_env_interpolation_and_dotenv(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            env_file = Path(td) / ".env"
            env_file.write_text("PORT=9090\n# comment\nexport TAG='1.2.3'\n", encoding="utf-8")
            loaded = load_dotenv(env_file)
            self.assertEqual(loaded["PORT"], "9090")
            self.assertEqual(loaded["TAG"], "1.2.3")
            out = interpolate_env("image: app:${TAG}\nport: ${PORT}:${UNSET:-80}", loaded)
            self.assertEqual(out, "image: app:1.2.3\nport: 9090:80")

    def test_empty_leaf_value_is_none_not_dict(self) -> None:
        raw = interpolate_env(
            "services:\n  app:\n    environment:\n      EMPTY_VAR: ${EMPTY_VAR:-}\n      SET_VAR: ok\nvolumes:\n  data:\n",
            {},
        )
        doc = parse_yaml(raw)
        self.assertIsNone(doc["services"]["app"]["environment"]["EMPTY_VAR"])
        self.assertEqual(doc["services"]["app"]["environment"]["SET_VAR"], "ok")
        self.assertIn("data", doc["volumes"])


if __name__ == "__main__":
    unittest.main()
