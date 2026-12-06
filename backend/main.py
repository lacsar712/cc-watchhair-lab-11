# -*- coding: utf-8 -*-
from __future__ import annotations
import json
import os
import tornado.ioloop
import tornado.web
from http_core import boot, handle

PORT = int(os.environ.get("WATCHHAIR_PORT") or "14300")


class AllHandler(tornado.web.RequestHandler):
    def _run(self):
        path = self.request.uri
        body = None
        if self.request.method == "POST":
            try:
                body = json.loads(self.request.body.decode() or "{}")
            except Exception:
                body = {}
        cookies = {k: self.get_cookie(k) for k in self.request.cookies.keys()}
        headers = {k: v for k, v in self.request.headers.items()}
        st, b, ct, set_c, del_c, redir = handle(self.request.method, path, body, cookies, headers)
        if redir:
            self.redirect(redir)
            return
        if set_c:
            self.set_cookie(set_c[0], set_c[1], httponly=True, path="/")
        if del_c:
            self.clear_cookie(del_c, path="/")
        self.set_status(st)
        self.set_header("Content-Type", ct)
        self.write(b)

    def get(self, *args, **kwargs):
        self._run()

    def post(self, *args, **kwargs):
        self._run()


def create_app():
    boot()
    return tornado.web.Application([(r"/(.*)", AllHandler)])


def main() -> None:
    app = create_app()
    app.listen(PORT, address="0.0.0.0")
    tornado.ioloop.IOLoop.current().start()


if __name__ == "__main__":
    main()
