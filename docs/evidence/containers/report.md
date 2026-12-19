# The container images, built and tried (DEC-132)

19 Dec 2026, Docker 29.10 on Windows 11 (Linux containers, x86-64). `backend/Dockerfile` and
`frontend/Dockerfile` were built, and `docker compose --profile app` ran the whole system from
them as a separate trial: own database, random passwords, other ports, and a gateway address that
does not exist. The trial was removed afterwards; the images are still there.

| Checked | Result |
|---|---|
| Both images build | Yes: `dual-lens-backend` 352 MB, `dual-lens-web` 296 MB |
| Order of the start | Database, then `setup` (tables and limited login), then the API and the worker, then the website |
| API | `/health` and `/ready` answer 200; without Supabase nobody can sign in (503) |
| Website | Start page 200, all 13 of its scripts and styles load, the security policy allows only this API |
| Rights | The API and the worker run as user 10001, the website as 1000; the program folder cannot be written |
| Database login | `dual_lens_login` is no superuser, makes no roles and does not bypass row security |
| Secrets | No setting of ours with a secret is in the images; no `.env` and no tests; the API and the worker do not have the owner's password |
| Uploaded files | The API and the worker share one folder, and both can write to it |
| Reading files on Linux | All nine demo files give exactly the same result as on Windows |
| Memory limit of the file reader (Linux only) | A request for 2 GB is refused |
| Daily clean-up in the container | Exit code 0 on the empty system |
| Stopping | Each part ends by itself within 1.5 s |
| Starting again with existing data | Works; `setup` can run again |

## Not tried

- An evaluation in the containers: it needs the real gateway. The worker started and waited for work.
- Sign-in and uploads through the website: they need a Supabase project.
- A scan of the operating-system packages in the base images.
- ARM computers, Render and Vercel.
