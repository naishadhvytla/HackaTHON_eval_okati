/**
 * Stands in for the API in tests of whole pages:
 *
 *     vi.mock("@/api/client", async () => (await import("<path>/tests/fake-api")).client);
 *     serve({ "GET /hackathons": { hackathons: [], has_more: false } });
 */
import { answer } from "./person";

interface Request {
  params?: { path?: Record<string, string>; query?: Record<string, unknown> };
  body?: unknown;
  parseAs?: string;
}
type Route = (request: Request) => unknown;

let routes: Record<string, unknown> = {};
let asked: { route: string; request: Request }[] = [];

/** Forgets everything before, and answers from now on like this. */
export function serve(answers: Record<string, unknown>): void {
  routes = { ...answers };
  asked = [];
}

/** From now on this route answers differently. */
export function change(answers: Record<string, unknown>): void {
  routes = { ...routes, ...answers };
}

export const requests = (route: string): Request[] =>
  asked.filter((one) => one.route === route).map((one) => one.request);

const call =
  (method: string) =>
  async (path: string, request: Request = {}) => {
    const route = `${method} ${path}`;
    if (!(route in routes)) throw new Error(`The test has no answer for ${route}.`);
    asked.push({ route, request });
    const given = routes[route];
    const data = typeof given === "function" ? await (given as Route)(request) : given;
    const isAnswer = typeof data === "object" && data !== null && "response" in data;
    return isAnswer ? data : answer(data);
  };

export const client = {
  api: { GET: call("GET"), POST: call("POST"), PUT: call("PUT"), DELETE: call("DELETE") },
};
