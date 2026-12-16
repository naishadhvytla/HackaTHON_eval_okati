import type { Metadata } from "next";
import { Atkinson_Hyperlegible_Next } from "next/font/google";

import { Providers } from "@/components/providers";

import "./globals.css";

// Made for readers with low vision: digits and letters that are easily confused look different.
const atkinson = Atkinson_Hyperlegible_Next({ variable: "--font-atkinson", subsets: ["latin"] });

// The content security policy has a new number for every request, so no page can be made beforehand.
export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: { default: "Dual Lens", template: "%s | Dual Lens" },
  description: "Two independent AI evaluations, fixed rules, and a human judge for every doubt",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={atkinson.variable}>
      <body className="flex min-h-dvh flex-col font-sans text-base antialiased">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
