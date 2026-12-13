"""Internal laboratory webhook: retain only bounded alert names, states and opaque dedup IDs."""
from collections import deque
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import uuid

ALERTS = frozenset({'OficinaApiIndisponivel', 'OficinaFalhaProcessamentoOS', 'OficinaFalhaIntegracao',
                    'OficinaOSDemorada', 'BusinessMetricsQueryUnavailable', 'OficinaCanaryDelivery'})
MAX_BODY = 65536
MAX_EVENTS = 500


def validation_uuid(value):
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch('[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}', value):
        raise ValueError('Invalid validation identity')
    return str(uuid.UUID(value))


def notifications(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get('alerts'), list) or len(payload['alerts']) > 100:
        raise ValueError('Invalid webhook payload')
    result = []
    for alert in payload['alerts']:
        if not isinstance(alert, dict) or not isinstance(alert.get('labels'), dict):
            raise ValueError('Invalid alert')
        name = alert['labels'].get('alertname')
        state = alert.get('status')
        fingerprint = alert.get('fingerprint', '')
        if name not in ALERTS or state not in {'firing', 'resolved'} or not isinstance(fingerprint, str) or not re.fullmatch('[0-9a-f]{16}', fingerprint):
            raise ValueError('Unrecognized alert identity or lifecycle state')
        validation_id = validation_uuid(alert['labels'].get('validation_id'))
        dedup = hashlib.sha256((name + '\0' + fingerprint + '\0' + (validation_id or '')).encode()).hexdigest()[:32]
        result.append({'alertname': name, 'status': state, 'dedup': dedup,
                       'validation_id': validation_id})
    return result


class EventStore:
    def __init__(self, path):
        self.path = Path(path)
        self.events = deque(maxlen=MAX_EVENTS)
        if self.path.exists():
            if self.path.is_symlink() or self.path.stat().st_size > 131072:
                raise ValueError('Invalid event store')
            saved = json.loads(self.path.read_text(encoding='utf-8'))
            if not isinstance(saved, list) or len(saved) > MAX_EVENTS:
                raise ValueError('Invalid event store')
            for event in saved:
                if set(event) != {'alertname', 'status', 'dedup', 'validation_id'} or event['alertname'] not in ALERTS or event['status'] not in {'firing', 'resolved'} or not re.fullmatch('[0-9a-f]{32}', event['dedup']):
                    raise ValueError('Invalid stored event')
                validation_uuid(event['validation_id'])
                self.events.append(event)

    def add(self, entries):
        latest = {event['dedup']: event['status'] for event in self.events}
        for entry in entries:
            if latest.get(entry['dedup']) != entry['status']:
                self.events.append(entry)
                latest[entry['dedup']] = entry['status']
        temporary = self.path.with_suffix('.tmp')
        with temporary.open('w', encoding='utf-8') as output:
            json.dump(list(self.events), output, separators=(',', ':'))
        os.replace(temporary, self.path)


def handler(store):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, *_args):
            pass

        def reply(self, status, value=None):
            data = b'' if value is None else json.dumps(value, separators=(',', ':')).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            if data:
                self.wfile.write(data)

        def do_GET(self):
            if self.path == '/health':
                self.reply(200, {'status': 'up'})
            elif self.path == '/events':
                self.reply(200, list(store.events))
            else:
                self.reply(404)

        def do_POST(self):
            if self.path != '/alerts':
                self.reply(404)
                return
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= MAX_BODY or self.headers.get('Transfer-Encoding') or self.headers.get('Content-Type', '').split(';', 1)[0].strip() != 'application/json':
                    raise ValueError('Invalid request')
                body = self.rfile.read(length)
                if len(body) != length:
                    raise ValueError('Incomplete request')
                entries = notifications(json.loads(body))
            except (ValueError, TypeError, UnicodeError):
                self.reply(400)
                return
            try:
                store.add(entries)
            except OSError:
                self.reply(503)
                return
            self.reply(204)
    return Handler


class QuietServer(HTTPServer):
    def handle_error(self, _request, _client_address):
        pass


if __name__ == '__main__':
    QuietServer(('0.0.0.0', 9094), handler(EventStore('/data/events.json'))).serve_forever()
