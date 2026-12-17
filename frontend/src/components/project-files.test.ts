import { expect, test } from "vitest";

import { downloadAddress } from "./project-files";

test("a download comes from our own server", () => {
  expect(downloadAddress("/files/abc").href).toBe("http://localhost:8000/files/abc");
});

test.each(["javascript:alert(1)", "data:text/html,x", "https://elsewhere.example/f", "//elsewhere/f"])(
  "a link to somewhere else is never followed: %s",
  (link) => {
    expect(() => downloadAddress(link)).toThrow("not one of our addresses");
  },
);
