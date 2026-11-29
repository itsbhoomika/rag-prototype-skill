"""A local stand-in for an OpenAI-compatible API, so dev/scripts/test_template.sh can run the whole
./ci.sh --live path with no real key or cost. It proves the wiring, not model or judge quality:
its "judge" only marks an answer wrong if it contains "cannot".

    python dev/tests/fake_model.py PORT_FILE MODE_FILE     (MODE_FILE holds "right" or "wrong")
"""
from __future__ import annotations

import json
import socketserver
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

PORT_FILE, MODE_FILE = Path(sys.argv[1]), Path(sys.argv[2])


def reply(system: str, user: str) -> dict:
    if system.startswith("You grade"):
        return {"correct": "cannot" not in user.split("System:")[-1], "why": "fake judge"}
    if "annual leave" in user.rsplit("Question:", 1)[-1]:
        verb = "cannot get" if MODE_FILE.read_text().strip() == "wrong" else "get"
        return {"answer": f"Staff {verb} 25 days of annual leave [P1].", "citations": ["P1"], "abstain": False}
    return {"answer": "", "citations": [], "abstain": True, "reason": "not in the passages"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        messages = {m["role"]: m["content"] for m in body["messages"]}
        out = json.dumps({
            "id": "fake", "object": "chat.completion", "created": 1, "model": body["model"],
            "choices": [{"index": 0, "finish_reason": "stop", "message": {
                "role": "assistant", "content": json.dumps(reply(messages["system"], messages["user"]))}}],
        }).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


class Server(HTTPServer):
    def server_bind(self):
        # Skip HTTPServer's own version: it looks up this machine's name, which can be slow.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


server = Server(("127.0.0.1", 0), Handler)
PORT_FILE.write_text(str(server.server_port))
server.serve_forever()
