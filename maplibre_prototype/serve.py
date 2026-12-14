"""Local-only development server with PMTiles HTTP byte-range support."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import argparse
import re

ROOT = Path(__file__).resolve().parent


class RangeHandler(SimpleHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def handle(self):
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError):
            pass  # A browser may cancel tile requests while panning or closing.

    def end_headers(self):
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Expose-Headers', 'ETag, Content-Range, Content-Length, Accept-Ranges')
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header('Access-Control-Allow-Methods', 'GET, HEAD, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Range, If-Match, If-Range')
        self.send_header('Content-Length', '0')
        self.end_headers()

    def send_head(self):
        self.byte_range = None
        path=Path(self.translate_path(self.path))
        if not path.is_file():return super().send_head()
        stat=path.stat();size=stat.st_size
        etag=f'"{stat.st_mtime_ns:x}-{size:x}"'
        if self.headers.get('If-Match') not in [None,'*',etag]:
            self.send_response(412);self.send_header('Content-Length','0');self.end_headers();return None
        if self.headers.get('If-None-Match')==etag and not self.headers.get('Range'):
            self.send_response(304);self.send_header('ETag',etag);self.end_headers();return None
        request_range=self.headers.get('Range')
        if self.headers.get('If-Range') not in [None,etag]:request_range=None
        start,end=0,size-1
        if request_range:
            match=re.fullmatch(r'bytes=(\d*)-(\d*)',request_range.strip())
            try:
                if not match or not any(match.groups()):raise ValueError()
                if match[1]:start=int(match[1]);end=min(int(match[2]) if match[2] else size-1,size-1)
                else:
                    length=int(match[2])
                    if length<=0:raise ValueError()
                    start=max(0,size-length)
                if start>end or start>=size:raise ValueError()
            except ValueError:
                self.send_response(416);self.send_header('Content-Range',f'bytes */{size}')
                self.send_header('Content-Length','0');self.end_headers();return None
            self.byte_range=(start,end)
        stream=path.open('rb');stream.seek(start)
        self.send_response(206 if self.byte_range else 200)
        if self.byte_range:self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
        content_type='application/vnd.pmtiles' if path.suffix=='.pmtiles' else self.guess_type(str(path))
        if path.name.endswith('.json.gz'):
            content_type='application/json';self.send_header('Content-Encoding','gzip')
        self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(end-start+1))
        self.send_header('ETag',etag)
        self.send_header('Last-Modified',self.date_time_string(stat.st_mtime))
        self.send_header('Cache-Control','no-cache')
        self.end_headers();return stream

    def copyfile(self, source, outputfile):
        try:
            if self.byte_range is None:return super().copyfile(source,outputfile)
            remaining=self.byte_range[1]-self.byte_range[0]+1
            while remaining:
                data=source.read(min(65536,remaining))
                if not data:break
                outputfile.write(data);remaining-=len(data)
        except (BrokenPipeError,ConnectionResetError):pass

    def log_message(self, format, *args):
        # Keep the terminal readable while the map requests individual tiles.
        if len(args)>1 and str(args[1]) not in ['200','206','304']:
            super().log_message(format,*args)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=8000)
    args=parser.parse_args()
    if not (ROOT/'assets/nyc.pmtiles').exists():
        parser.error('assets/nyc.pmtiles is missing; build_assets.py must be run first')
    try:server=ThreadingHTTPServer(('127.0.0.1',args.port),partial(RangeHandler,directory=str(ROOT)))
    except OSError as error:parser.exit(1,f'{error}; try --port 8001\n')
    print(f'Prototype: http://127.0.0.1:{args.port}/\nCtrl+C stops the server.',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()


if __name__=='__main__':main()
