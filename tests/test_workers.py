import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from ayllu_core.evaluation.trial import verify
from ayllu_core.runtime.dispatch import approve, prepare
from ayllu_core.runtime.workers import decode, run


class Tests(unittest.TestCase):
    def test_oracle(self):
        self.assertTrue(verify('["A","B","C","D"]'))
        for bad in ['["A","A","B","C","D"]','["C","B","A","D"]','"done"', 'bad']:
            self.assertFalse(verify(bad))

    def test_codex(self):
        rows=[{"type":"item.completed","item":{"type":"agent_message","text":"ok"}},
              {"type":"turn.completed","usage":{"input_tokens":17,"output_tokens":8}}]
        self.assertEqual(decode("codex","\n".join(map(json.dumps,rows))),("ok",[(None,17,8)]))
        with self.assertRaises(ValueError):
            decode("codex",json.dumps(rows[0]))

    def test_claude(self):
        self.assertEqual(decode("claude",'{"result":"ok","modelUsage":{"haiku":{"inputTokens":10,"outputTokens":3}}}'),
                         ("ok",[("haiku",10,3)]))
        with self.assertRaises(ValueError):
            decode("claude",'{"is_error":true,"result":"bad"}')

    def test_gemini(self):
        raw='{"response":"yes","stats":{"models":{"flash":{"tokens":{"prompt":3,"candidates":1}}}}}'
        self.assertEqual(decode("gemini",raw),("yes",[("flash",3,1)]))

    def test_missing(self):
        team=Mock()
        run(team,"claude","haiku","hi","t",lambda *_: ("ok",[]))
        team.record.assert_not_called()
        self.assertEqual(team.bus.send.call_args_list[1].args[2],"usage_missing")

    def test_timeout(self):
        team=Mock()
        with self.assertRaises(TimeoutError):
            run(team,"claude","haiku","hi","t",Mock(side_effect=TimeoutError))
        self.assertEqual(team.bus.send.call_args.args[2],"worker_failed")

    def test_once(self):
        event={'kind': "assignment",'id': "1",'agent': "local",'thread': "t",'target': "claude",
                   'text': json.dumps({'task': "Review spelling",'tier': "routine",'model': "haiku"})}
        job=prepare(event)
        digest=hashlib.sha256(json.dumps(job,sort_keys=True).encode()).hexdigest()
        with tempfile.TemporaryDirectory() as folder:
            db=Path(folder)/"test.db"
            execute=Mock(side_effect=TimeoutError)
            with self.assertRaises(ValueError):
                approve(None,job,"wrong",db,execute)
            with self.assertRaises(TimeoutError):
                approve(None,job,digest,db,execute)
            with self.assertRaises(ValueError):
                approve(None,job,digest,db,execute)
            execute.assert_called_once()
        with self.assertRaises(ValueError):
            prepare(dict(event,text=event["text"].replace("haiku","opus")))
