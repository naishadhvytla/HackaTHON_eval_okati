import { queryOptions } from "@tanstack/react-query";

import { api, type Schema } from "./client";
import { unwrap } from "./problem";

const REFRESH = 4_000;

/** The submissions with their progress. It refreshes itself while evaluators work. */
export const submissionsQuery = (
  hackathonId: string,
  filter: { state?: Schema["SubmissionState"]; page?: number } = {},
) =>
  queryOptions({
    queryKey: ["hackathon", hackathonId, "submissions", filter],
    queryFn: () =>
      unwrap(
        api.GET("/hackathons/{hackathon_id}/submissions", {
          params: { path: { hackathon_id: hackathonId }, query: filter },
        }),
      ),
    refetchInterval: ({ state }) =>
      (state.data?.counts.UNDER_EVALUATION ?? 0) > 0 ? REFRESH : false,
  });

export const judgesQuery = (hackathonId: string) =>
  queryOptions({
    queryKey: ["hackathon", hackathonId, "judges"],
    queryFn: () =>
      unwrap(
        api.GET("/hackathons/{hackathon_id}/judges", {
          params: { path: { hackathon_id: hackathonId } },
        }),
      ),
  });

/** Large hackathons are started in several requests (DEC-104). */
export async function startEvaluations(hackathonId: string): Promise<number> {
  let started = 0;
  for (;;) {
    const answer = await unwrap(
      api.POST("/hackathons/{hackathon_id}/evaluations", {
        params: { path: { hackathon_id: hackathonId } },
        body: {},
      }),
    );
    started += answer.started;
    if (answer.remaining === 0 || answer.started === 0) return started;
  }
}

/** Releases everything that is ready, and says how many still wait for something. */
export async function releaseResults(
  hackathonId: string,
): Promise<{ released: number; waiting: number }> {
  let released = 0;
  for (;;) {
    const answer = await unwrap(
      api.POST("/hackathons/{hackathon_id}/release", {
        params: { path: { hackathon_id: hackathonId } },
        body: {},
      }),
    );
    released += answer.released;
    if (answer.waiting === 0 || answer.released === 0) return { released, waiting: answer.waiting };
  }
}
