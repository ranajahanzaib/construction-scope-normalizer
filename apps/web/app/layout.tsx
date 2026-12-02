import type { Metadata } from "next";
import "./globals.css";
export const metadata: Metadata = {
  title: "ScopeAtlas — Construction Intelligence",
  description:
    "Cross-municipality construction scope normalization and machine learning research.",
};
export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <meta name="color-scheme" content="light dark" />
        <script
          dangerouslySetInnerHTML={{
            __html: `try{var s=localStorage.getItem("color-scheme");if(s==="light"||s==="dark")document.querySelector('meta[name="color-scheme"]').content=s;}catch(e){}`,
          }}
        />
      </head>
      <body>{children}</body>
    </html>
  );
}
