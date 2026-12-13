"""Synthetic metrics for an isolated Prometheus only; never part of the API scrape."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os

PHASES = frozenset({'healthy', 'down', 'faults', 'recovered'})


class State:
    def __init__(self):
        self.phase = 'healthy'
        self.counter = 0

    def change(self, phase):
        if phase not in PHASES:
            raise ValueError('Unknown canary phase')
        if phase == 'faults' and self.phase != 'faults':
            self.counter += 1
        self.phase = phase

    def metrics(self):
        query_ok = 0 if self.phase == 'faults' else 1
        age = 86401 if self.phase == 'faults' else 0
        return (f'oficina_observabilidade_consulta_sucesso {query_ok}\n'
                f'oficina_os_status_mais_antiga_seconds{{status="EM_EXECUCAO"}} {age}\n'
                '# TYPE oficina_os_processamento_erros_total counter\n'
                f'oficina_os_processamento_erros_total{{operacao="abertura"}} {self.counter}\n'
                '# TYPE oficina_integracao_requisicoes_total counter\n'
                f'oficina_integracao_requisicoes_total{{integracao="jwks",resultado="erro"}} {self.counter}\n'
                'oficina_integracao_requisicoes_total{integracao="smtp",resultado="sucesso"} 17\n'
                'oficina_os_tempo_status_seconds_sum{status="EM_EXECUCAO"} 500\n'
                'oficina_os_tempo_status_seconds_count{status="EM_EXECUCAO"} 3\n')


def handler(state, validation_id):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, *_args):
            pass

        def do_GET(self):
            if self.path not in {'/health', '/metrics'}:
                self.send_error(404)
                return
            body = b'up' if self.path == '/health' else state.metrics().encode()
            self.send_response(503 if self.path == '/metrics' and state.phase == 'down' else 200)
            self.send_header('Content-Type', 'text/plain; version=0.0.4')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if self.path != '/state' or not 0 < length <= 256 or self.headers.get('Transfer-Encoding'):
                    raise ValueError('Invalid control request')
                payload = json.loads(self.rfile.read(length))
                if set(payload) != {'validation_id', 'phase'} or payload['validation_id'] != validation_id:
                    raise ValueError('Canary identity mismatch')
                state.change(payload['phase'])
            except (ValueError, TypeError):
                self.send_response(400)
            else:
                self.send_response(204)
            self.send_header('Content-Length', '0')
            self.end_headers()
    return Handler


if __name__ == '__main__':
    HTTPServer(('0.0.0.0', 9095), handler(State(), os.environ['VALIDATION_ID'])).serve_forever()
