import http from "k6/http";
import { check, sleep } from "k6";

const BASE_URL = __ENV.BASE_URL || "http://127.0.0.1:8765";

export const options = {
  vus: 20,
  duration: "20s",
  thresholds: {
    http_req_failed: ["rate<0.01"],
    http_req_duration: ["p(95)<250"],
  },
};

export function setup() {
  const res = http.get(`${BASE_URL}/api/workflows`);
  check(res, { "setup workflows 200": (r) => r.status === 200 });
  const body = res.json();
  return {
    workflowId: body.workflows && body.workflows.length ? body.workflows[0].workflow_id : null,
  };
}

export default function (data) {
  const r = Math.random();
  let res;
  if (r < 0.25) {
    res = http.get(`${BASE_URL}/api/health`);
  } else if (r < 0.45) {
    res = http.get(`${BASE_URL}/api/stats`);
  } else if (r < 0.65) {
    res = http.get(`${BASE_URL}/api/workflows`);
  } else if (r < 0.8 && data.workflowId) {
    res = http.get(`${BASE_URL}/api/workflows/${data.workflowId}`);
  } else if (r < 0.92 && data.workflowId) {
    res = http.get(`${BASE_URL}/api/workflows/${data.workflowId}/verify`);
  } else {
    res = http.get(`${BASE_URL}/api/config`);
  }

  check(res, { "status is 200": (resp) => resp.status === 200 });
  sleep(0.05);
}
