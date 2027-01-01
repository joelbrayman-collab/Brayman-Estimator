import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "CalibraytAI V2 | Construction and service management",
  description: "Manage service calls, Quick Quotes and construction projects. Track crew time, supplier orders, invoices and projected profit with CalibraytAI V2.",
  icons: {
    icon: "/favicon.svg",
    shortcut: "/favicon.svg",
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="antialiased">{children}</body>
    </html>
  );
}
