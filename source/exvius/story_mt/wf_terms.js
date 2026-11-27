export const meta = {
  name: 'ffbe-story-terms',
  description: 'Haiku: fix one Traditional Chinese rendering for each FFBE proper noun the official glossary lacks',
  phases: [{ title: 'Terms', model: 'haiku' }],
}
const DIR = args.dir
const DONE = { type: 'object', properties: { written: { type: 'integer' } }, required: ['written'] }
phase('Terms')
const prompt = (name) => `You are building a glossary for translating the mobile RPG FINAL FANTASY BRAVE EXVIUS into Traditional Chinese (Taiwan), matching the game's official Traditional Chinese localization.

Read the file ${DIR}/terms/${name}.txt with the Read tool. Each entry starts with a line "### N<TAB>TERM" (an English word or phrase), followed by OFFICIAL EN/ZH pairs (official lines that use the term, with their official Chinese) and CONTEXT EN/JA lines (lines still to translate, with the Japanese original when known).

For every entry decide the Chinese rendering of TERM:
- If the OFFICIAL ZH lines show how the term is rendered, copy that rendering exactly (find the part of the Chinese that corresponds to the term).
- Otherwise, if the JA context contains the name in katakana/kanji, render it the way the official Taiwan localization would (standard FF transliterations, e.g. Moogle 莫古利, Chocobo 陸行鳥, Esper 幻獸, Crystal 水晶).
- Otherwise translate or transliterate it naturally in Traditional Chinese.
- Write "-" when TERM is not a name or term at all: interjections and sounds (Hmph, Hehe, Phew, Wh-what), ordinary capitalised words, sentence fragments, or anything you cannot tell.
- Keep renderings consistent across entries (Zoldaad and Zoldad are the same country; a title + name uses the name's rendering).

Write ${DIR}/terms_out/${name}.txt with the Write tool: one line per entry, in order, formatted "N<TAB>rendering" (a real tab character between them), nothing else. Every N from the input must appear exactly once.
Finally return the number of lines you wrote.`
const names = args.names
const results = await parallel(names.map(n => () =>
  agent(prompt(n), { label: `terms ${n}`, phase: 'Terms', model: 'haiku', schema: DONE })))
return { finished: results.filter(Boolean).length, of: names.length }
