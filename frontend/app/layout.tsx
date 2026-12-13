import type { Metadata, Viewport } from "next";
import { GeistMono } from "geist/font/mono";
import { GeistSans } from "geist/font/sans";

import { AppInstall } from "@/components/install-app";
import { Providers } from "@/components/providers";

import "./globals.css";

export const metadata: Metadata = {
  title: { default: "RayHR", template: "%s · RayHR" },
  description: "RayHR — Your Intelligent People Operations Partner.",
  // Added to an iPhone's home screen (Share › Add to Home Screen), it opens full-screen.
  appleWebApp: { capable: true, title: "RayHR", statusBarStyle: "default" },
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f8f9fc" },
    { media: "(prefers-color-scheme: dark)", color: "#12151f" },
  ],
};

// Applies the saved theme before first paint to avoid a flash.
const themeScript = `try{if(localStorage.getItem("rayhr-theme")==="dark")document.documentElement.classList.add("dark")}catch(e){}`;

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en-GB" className={`${GeistSans.variable} ${GeistMono.variable} h-full antialiased`} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body className="min-h-full font-sans">
        <Providers>{children}</Providers>
        <AppInstall />
      </body>
    </html>
  );
}
