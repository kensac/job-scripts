import { connection } from 'next/server'
import { BASE_PATH } from '@/lib/base-path'
import { securityTxt } from '@/lib/security-txt'

/** Served at {base path}/.well-known/security.txt. Under a base path, the
 *  reverse proxy in front maps the origin's /.well-known/security.txt here. */
export async function GET() {
  await connection()
  return new Response(
    securityTxt({
      contact: process.env.SECURITY_CONTACT,
      publicUrl: process.env.JOBTRACKER_PUBLIC_URL,
      basePath: BASE_PATH,
      now: new Date(),
    }),
    { headers: { 'content-type': 'text/plain; charset=utf-8' } },
  )
}
