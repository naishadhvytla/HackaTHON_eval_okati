import { queryOptions } from "@tanstack/react-query";

import { api } from "./client";
import { unwrap } from "./problem";

/** What is asked for in more than one place. The keys say what a change has to refresh. */

export const hackathonQuery = (id: string) =>
  queryOptions({
    queryKey: ["hackathon", id],
    queryFn: () =>
      unwrap(api.GET("/hackathons/{hackathon_id}", { params: { path: { hackathon_id: id } } })),
  });

export const teamQuery = (hackathonId: string) =>
  queryOptions({
    queryKey: ["hackathon", hackathonId, "team"],
    queryFn: () =>
      unwrap(
        api.GET("/hackathons/{hackathon_id}/team", {
          params: { path: { hackathon_id: hackathonId } },
        }),
      ),
  });

export const rubricsQuery = (hackathonId: string) =>
  queryOptions({
    queryKey: ["hackathon", hackathonId, "rubrics"],
    queryFn: () =>
      unwrap(
        api.GET("/hackathons/{hackathon_id}/rubrics", {
          params: { path: { hackathon_id: hackathonId } },
        }),
      ),
  });

export const projectQuery = (id: string) =>
  queryOptions({
    queryKey: ["project", id],
    queryFn: () =>
      unwrap(api.GET("/submissions/{submission_id}", { params: { path: { submission_id: id } } })),
  });
