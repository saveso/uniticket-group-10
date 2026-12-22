"""L'indicizzazione all'avvio: solo nel processo del server, e riprova le categorie non riuscite."""

from unittest import TestCase
from unittest.mock import patch

from initial_indexing.apps import index_all, serves_pages


class ServesPagesTests(TestCase):
    def serves(self, argv, run_main=None):
        env = {"RUN_MAIN": run_main} if run_main else {}
        with patch("initial_indexing.apps.sys.argv", argv), patch.dict("os.environ", env, clear=True):
            return serves_pages()

    def test_only_the_server_indexes(self):
        for command in ("migrate", "loaddata", "collectstatic", "shell", "test"):
            self.assertFalse(self.serves(["manage.py", command]), command)
        # con l'autoreload il server è il processo figlio
        self.assertFalse(self.serves(["manage.py", "runserver", "0.0.0.0:8000"]))
        self.assertTrue(self.serves(["manage.py", "runserver", "0.0.0.0:8000"], run_main="true"))
        self.assertTrue(self.serves(["manage.py", "runserver", "0.0.0.0:8000", "--noreload"]))
        self.assertTrue(self.serves(["/usr/local/bin/gunicorn", "uni_ticket_project.wsgi"]))


class IndexAllTests(TestCase):
    def test_a_category_that_fails_is_tried_again(self):
        calls = []

        def upsert(category_id):
            calls.append(category_id)
            if category_id == 2 and calls.count(2) == 1:
                raise ConnectionError("Ollama non ancora pronto")

        self.assertEqual(index_all(upsert, [1, 2, 3], wait=0), [])
        self.assertEqual(calls, [1, 2, 3, 2])

    def test_after_the_last_try_the_missing_ones_are_returned(self):
        def upsert(category_id):
            if category_id == 3:
                raise ConnectionError("Qdrant non risponde")

        with self.assertLogs("initial_indexing", "WARNING") as logs:
            self.assertEqual(index_all(upsert, [1, 3], retries=2, wait=0), [3])
        # sia mentre riprova sia alla fine il log dice perché
        self.assertEqual(len(logs.output), 2)
        for line in logs.output:
            self.assertIn("Qdrant non risponde", line)
