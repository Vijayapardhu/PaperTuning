import { sql } from "drizzle-orm";
import { getDb } from "../../../db/client";

export const dynamic = "force-dynamic";

export async function GET(): Promise<Response> {
  await getDb().execute(sql`select 1`);
  return Response.json({ ok: true });
}
