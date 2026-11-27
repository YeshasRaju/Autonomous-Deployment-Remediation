import socketserver


class DatabaseConnectionHandler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.recv(1)


class DatabaseServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    with DatabaseServer(("0.0.0.0", 5432), DatabaseConnectionHandler) as server:
        server.serve_forever()
