import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from kpmg.medical_chat import api
from kpmg.medical_chat.qa import ChatService


class MedicalConfigurationTests(unittest.TestCase):
    def test_env_deployment_names_apply_to_service_and_readiness(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".env").write_text(
                "AZURE_OPENAI_CHAT_DEPLOYMENT=custom-chat\n"
                "AZURE_OPENAI_EMBEDDING_DEPLOYMENT=custom-ada\n")
            calls = []

            def open_index(source, path, deployment):
                calls.append(deployment)
                return sqlite3.connect(":memory:")

            with patch.dict(os.environ, {}, clear=True), \
                    patch.object(api, "ROOT", root), \
                    patch.object(api, "open_index", side_effect=open_index):
                service = ChatService.from_environment(root)
                self.assertEqual(service.chat_deployment, "custom-chat")
                self.assertEqual(service.embedding_deployment, "custom-ada")
                self.assertEqual(api.ready(), {"status": "ready"})
                self.assertEqual(calls, ["custom-ada"])


if __name__ == "__main__":
    unittest.main()
