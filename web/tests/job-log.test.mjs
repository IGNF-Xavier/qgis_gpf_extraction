import test from "node:test";
import assert from "node:assert/strict";
import { ApiError, ExtractionApi } from "../js/api.js";
import { failureLog, redactSecrets } from "../js/job-log.js";

const TOKEN = "jeton-opaque-0123456789abcdef";
const JWT = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJ4In0.c2lnbmF0dXJl";

const response = (status, body) => ({
  ok: status < 400,
  status,
  text: async () => (typeof body === "string" ? body : JSON.stringify(body)),
  json: async () => body,
});

const apiReturning = (status, body, calls = []) =>
  new ExtractionApi({
    getToken: () => TOKEN,
    fetchImpl: async (url, init) => {
      calls.push({ url, init });
      return response(status, body);
    },
  });

test("journal : le detail de l'erreur « Job en erreur », retours à la ligne compris", async () => {
  const calls = [];
  const api = apiReturning(500, { title: "Job en erreur", status: 500, detail: "Étape 1 : ok\nErreur SQL : colonne « x » inconnue\n" }, calls);
  assert.equal(await api.getJobFailureLog("j1"), "Étape 1 : ok\nErreur SQL : colonne « x » inconnue");
  assert.match(calls[0].url, /\/jobs\/j1\/results$/);
  assert.equal(calls[0].init.headers.Authorization, `Bearer ${TOKEN}`);
});

test("journal : corps sans detail ou non JSON affiché tel quel, vide s'il n'y a rien", () => {
  assert.equal(failureLog("<html>Erreur</html>"), "<html>Erreur</html>");
  assert.equal(failureLog('{"title":"Job en erreur"}'), '{"title":"Job en erreur"}');
  assert.equal(failureLog('{"detail":{"etape":"x"}}'), '{\n  "etape": "x"\n}');
  assert.equal(failureLog(""), "");
  assert.equal(failureLog(undefined), "");
});

test("journal : ni le jeton courant ni ce qui ressemble à un jeton", async () => {
  const detail = `jeton ${TOKEN}\nAuthorization: Bearer abcdefgh12345678ijkl\n${JWT}\nurl?access_token=zzzzzzzzzzzz&x=1`;
  const log = await apiReturning(500, { detail }).getJobFailureLog("j1");
  for (const secret of [TOKEN, "abcdefgh12345678ijkl", JWT, "zzzzzzzzzzzz"]) assert.ok(!log.includes(secret), secret);
  assert.match(log, /Authorization: Bearer \[jeton masqué\]/);
  assert.match(log, /access_token=\[jeton masqué\]&x=1/);
  assert.equal(redactSecrets("Erreur sur la table batiment"), "Erreur sur la table batiment");
});

test("journal : un autre refus (401, 404, 410) reste une erreur", async () => {
  for (const status of [401, 404, 410]) {
    await assert.rejects(apiReturning(status, { detail: "non" }).getJobFailureLog("j1"), (error) => error instanceof ApiError && error.status === status);
  }
});

test("journal : réponse 200 (job finalement réussi), champ logs, sans jeton", async () => {
  assert.equal(await apiReturning(200, { logs: `fin ${TOKEN}` }).getJobFailureLog("j1"), "fin [jeton masqué]");
});

test("journal : une entrée par ligne quand le service les met dans une liste JSON", () => {
  const entries = ["10:00 INFO ouverture", "10:01 ERROR conversion de pylone"];
  const body = JSON.stringify({ detail: "Le job est en erreur\nLogs :\n" + JSON.stringify(entries) });
  assert.equal(failureLog(body), "Le job est en erreur\nLogs :\n" + entries.join("\n"));
  assert.equal(failureLog(JSON.stringify({ detail: "[1, 2]\n[incomplet" })), "[1, 2]\n[incomplet");
});
