    def test_cli_reader_ignores_json_diagnostics_without_mjai_type(self):
        import io
        reply = MODULE.read_cli_reply(io.StringIO(
            '{"message":"starting model"}\n'
            '{"type":"none"}\n'
        ))
        self.assertEqual(reply, {"type": "none"})

    def test_cli_reader_accepts_mikiri_analysis_session_result(self):
        import io
        import json
        result = {
            "acted": True,
            "reply": {"type": "dahai", "pai": "5p"},
            "top_k": [{"prob": 0.73, "mjai": {"type": "dahai", "pai": "5p"}}],
        }
        reply = MODULE.read_cli_reply(io.StringIO(
            '{"message":"starting model"}\n' + json.dumps(result) + "\n"
        ))
        self.assertEqual(reply, result)

