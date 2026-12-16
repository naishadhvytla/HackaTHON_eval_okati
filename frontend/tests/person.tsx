import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, type RenderResult } from "@testing-library/react";
import type { ReactElement } from "react";

/** Renders something that asks the API. Nothing is tried twice, so a test does not wait. */
export function renderPage(page: ReactElement): RenderResult {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{page}</QueryClientProvider>);
}

/** An answer of the API as openapi-fetch gives it. */
export function answer(data: unknown, status = 200) {
  return { data, response: new Response(null, { status }) };
}

export function refusal(code: string, message: string, status: number, fields: unknown[] = []) {
  const error = { error: { code, message, fields, request_id: "r-1" } };
  return { error, response: new Response(null, { status }) };
}
