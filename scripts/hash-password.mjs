// Make a USERS entry for the site's sign-in: node scripts/hash-password.mjs NAME BUCKET [BUCKET…]
// Asks for the password (not echoed; prompts on stderr) and prints only the JSON entry on stdout,
// "NAME": {"password": "pbkdf2$…", "buckets": [BUCKET…]}, to merge into the USERS secret. BUCKET "*"
// means every private bucket. The password itself is never stored or printed.
import { hashPassword } from "../lib/password.js";
import { BUCKET_NAME } from "../lib/users.js";
import readline from "node:readline";

const [name, ...buckets] = process.argv.slice(2);
if (!name || !buckets.length) { console.error("usage: node scripts/hash-password.mjs NAME BUCKET [BUCKET…]   (BUCKET * = every private bucket)"); process.exit(2); }
const bad = buckets.filter((s) => s !== "*" && !BUCKET_NAME.test(s));
if (bad.length) { console.error(`private bucket names are lowercase letters, digits and dashes: ${bad.join(", ")}`); process.exit(2); }

function ask(prompt) {
  return new Promise((resolve) => {
    const rl = readline.createInterface({ input: process.stdin, output: process.stderr, terminal: true });
    rl._writeToOutput = (s) => { if (s.includes(prompt)) process.stderr.write(s); };   // hide typing
    rl.question(prompt, (answer) => { rl.close(); process.stderr.write("\n"); resolve(answer); });
  });
}

const pw = await ask("Password: ");
if (pw !== await ask("Again: ")) { console.error("The passwords differ."); process.exit(1); }
if (pw.length < 4) { console.error("Use at least 4 characters."); process.exit(1); }
console.log(`${JSON.stringify(name)}: ${JSON.stringify({ password: await hashPassword(pw), buckets })}`);
