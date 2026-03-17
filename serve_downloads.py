import http.server
import socketserver
import os

PORT = 8080
DIRECTORY = r"C:\Users\navee\Downloads"

class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=DIRECTORY, **kwargs)
        
    def guess_type(self, path):
        ctype = super().guess_type(path)
        if path.endswith(".csv"):
            return "text/plain" # Serve CSV as text so browser displays it instead of downloading
        if path.endswith(".pdf"):
            return "application/pdf"
        return ctype

with socketserver.TCPServer(("", PORT), Handler) as httpd:
    print(f"Serving {DIRECTORY} at port {PORT}")
    httpd.serve_forever()
