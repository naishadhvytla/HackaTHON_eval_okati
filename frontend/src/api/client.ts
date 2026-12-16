import createClient, { type Middleware } from "openapi-fetch";

import { accessToken } from "@/auth/client";
import { API_URL } from "@/lib/config";

import type { components, paths } from "./schema";

export type Schema = components["schemas"];

const signIn: Middleware = {
  async onRequest({ request }) {
    const token = await accessToken();
    if (token !== null) request.headers.set("Authorization", `Bearer ${token}`);
    return request;
  },
};

/** Every request goes through here, so every one carries the token of the person. */
export const api = createClient<paths>({ baseUrl: API_URL });
api.use(signIn);
