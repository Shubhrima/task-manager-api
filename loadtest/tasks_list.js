import http from 'k6/http';
import { check } from 'k6';

const BASE = __ENV.BASE_URL || 'http://127.0.0.1:8000';

export const options = {
  vus: 10,
  duration: '60s',
  thresholds: {
    http_req_failed: ['rate<0.01'],
  },
};

// Runs once: log in and share the token with all virtual users
export function setup() {
  const res = http.post(`${BASE}/auth/login`, {
    username: 'loadtest',
    password: 'password123',
  });
  check(res, { 'login ok': (r) => r.status === 200 });
  return { token: res.json('access_token') };
}

export default function (data) {
  const res = http.get(`${BASE}/tasks?limit=50`, {
    headers: { Authorization: `Bearer ${data.token}` },
  });
  check(res, {
    'status 200': (r) => r.status === 200,
    'got tasks': (r) => r.json().length > 0,
  });
}