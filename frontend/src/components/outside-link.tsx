/**
 * A link that a team typed in. It shows its whole address, so nobody is led somewhere else, and the
 * other page learns nothing about ours. Anything but https stays text.
 */
export function OutsideLink({ href }: { href: string }) {
  if (!href.startsWith("https://")) return <span className="break-all">{href}</span>;
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer nofollow"
      className="break-all underline"
    >
      {href}
      {" "}
                <span className="sr-only">(opens in a new tab)</span>
    </a>
  );
}
