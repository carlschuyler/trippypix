// /logout: drop the session cookie and go back to the public photos.
import { cookieHeader } from "../lib/session.js";

export function onRequest({ request }) {
  return new Response(null, { status: 303, headers: {
    Location: "/", "Cache-Control": "no-store", "Set-Cookie": cookieHeader(request, "", 0),
  } });
}
