// Unit tests for the direction rule. Run: npm test (node --test, no packages).
const test = require("node:test");
const assert = require("node:assert/strict");
const { analyze, directionOf, wordDirection, hasRtl } = require("../src/detect.js");

// [expected, text]: expected = the language the sentence is written in.
const SENTENCES = [
  ["rtl", "اعمل deploy للـ staging على web-server-01 وبعدين restart للـ nginx"],
  ["rtl", "CRM فيه مشكلة في صفحة المهام"],
  ["rtl", "عايز اعمل extention تصلح الrtl"],
  ["ltr", "Fix the RTL bug in صفحة المهام please"],
  ["rtl", "شوف اللينك ده https://github.com/ekrako/bidi/blob/main/src/content.ts"],
  ["ltr", "The word مرحبا means hello in Arabic"],
  ["rtl", "WhatsApp Web و ChatGPT و Discord كلهم فيهم نفس المشكلة"],
  ["rtl", "ال API بيرجع error 500 لما بنبعت request من غير token"],
  ["ltr", "Please send me the invoice for فاتورة شهر نوفمبر"],
  ["rtl", "تمام"],
  ["rtl", "Meeting بكرة الساعة 3 مع Sara عشان ال KPIs"],
  ["rtl", "npm install خلص من غير errors"],
  ["rtl", "Omar: ممكن تبعتلي ال link بتاع ال report؟"],
  ["ltr", "I told him إن شاء الله and he agreed"],
  ["rtl", "Error: الملف مش موجود"],
  ["rtl", "السيرفر api.example.com واقع من الساعة 10:30"],
  ["ltr", "This is a normal English sentence."],
  ["rtl", "هذه جملة عربية عادية."],
  ["ltr", "Use the كلمة السر field to log in, then click دخول"],
  ["rtl", "ابعت الايميل على support@example.com النهارده"],
  // Added after the first round, not used to tune the thresholds.
  ["rtl", "React component مش بيعمل re-render بعد ما ال state تتغير"],
  ["rtl", "الـ invoice رقم INV-2026-0042 لسه pending"],
  ["rtl", "Google Docs بيقلب الكلام لما اكتب عربي وانجليزي مع بعض"],
  ["ltr", "Deploy finished, السلام عليكم everyone, logs are clean"],
  ["rtl", "يا جماعة ال build وقع تاني"],
  ["rtl", "@Omar شوف ال PR ده لو سمحت"],
  ["ltr", "Price: 25 EUR per month for the VPS خطة"],
  ["rtl", "السعر 25 EUR في الشهر للـ VPS"],
  ["rtl", "این یک جمله فارسی با کلمه server است"],
  ["rtl", "זה משפט בעברית עם המילה server בתוכו"],
  ["ltr", "Ok"],
  ["rtl", "ok تمام كده"],
  ["rtl", "1. افتح ال dashboard"],
  ["ltr", "Step 2: open the لوحة التحكم and check the CPU graph"],
];

// Known limit, kept visible: a short Arabic label in front of a long English
// quote is shown LTR, because most words are English. It still reads correctly
// (label on the left), it is just not what an Arabic writer would choose.
test("known limit: Arabic label + long English quote shows LTR", () => {
  assert.equal(directionOf("رد العميل: The server is down since morning, please help"), "ltr");
});

test("sentence set: every sentence gets the direction of its language", () => {
  const wrong = SENTENCES.filter(([want, text]) => directionOf(text) !== want)
    .map(([want, text]) => `${want} expected: ${text}`);
  assert.deepEqual(wrong, []);
});

test("text with no letters has no direction", () => {
  assert.equal(directionOf(""), null);
  assert.equal(directionOf("   "), null);
  assert.equal(directionOf("12:30 - 45%"), null);
  assert.equal(directionOf("🙂👍"), null);
});

test("a link alone does not vote", () => {
  assert.equal(analyze("https://example.com/some/long/english/path").dir, null);
  assert.equal(analyze("مرحبا https://example.com/a/b/c/d/e/f").dir, "rtl");
  assert.equal(analyze("مرحبا (https://example.com/a/b)").ltr, 0);
  assert.equal(analyze("كلمني على ali@example.com").ltr, 0);
});

test("word direction comes from its first letter", () => {
  assert.equal(wordDirection("الrtl"), "rtl");
  assert.equal(wordDirection("npm"), "ltr");
  assert.equal(wordDirection("500"), null);
  assert.equal(wordDirection("(ok)"), "ltr");
  assert.equal(wordDirection("ﻻ"), "rtl"); // Arabic presentation form (lam-alef)
});

test("force mode: any RTL word makes the text RTL, English-only stays LTR", () => {
  assert.equal(directionOf("Fix the RTL bug in صفحة المهام please", "force"), "rtl");
  assert.equal(directionOf("Fix the RTL bug please", "force"), "ltr");
});

test("hasRtl quick check", () => {
  assert.equal(hasRtl("hello"), false);
  assert.equal(hasRtl("hello مرحبا"), true);
  assert.equal(hasRtl("ﻻ"), true);
});

test("huge text is judged on its start and stays fast", () => {
  const big = "كلمة عربية ".repeat(50000) + "english ".repeat(50000);
  const t0 = process.hrtime.bigint();
  assert.equal(directionOf(big), "rtl");
  const ms = Number(process.hrtime.bigint() - t0) / 1e6;
  assert.ok(ms < 50, `took ${ms} ms`);
});

test("minified code does not freeze the link pattern", () => {
  const minified = "a.b(c);d@e.f;".repeat(20000) + "x@y.z";
  const t0 = process.hrtime.bigint();
  directionOf(minified);
  const ms = Number(process.hrtime.bigint() - t0) / 1e6;
  assert.ok(ms < 200, `took ${ms} ms`);
});
