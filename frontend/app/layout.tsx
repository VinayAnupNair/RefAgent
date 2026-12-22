import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Support agent",
  description: "An AI support agent that needs approval before it acts",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
