export const meta = {
  name: 'ffbe-story-translate',
  description: 'Haiku: translate FFBE story lines that have no official Chinese into Traditional Chinese, one batch file per agent',
  phases: [{ title: 'Translate', model: 'haiku' }],
}
const DIR = args.dir
const DONE = { type: 'object', properties: { written: { type: 'integer' } }, required: ['written'] }
phase('Translate')
const prompt = (name) => `You translate story dialogue from the mobile RPG FINAL FANTASY BRAVE EXVIUS into Traditional Chinese (Taiwan), in the style of the game's official Traditional Chinese localization.

Read ${DIR}/batches/${name}.txt with the Read tool. It starts with a GLOSSARY ("English => 中文"), then entries: a line "### N", a line "EN: ..." (the English line, with game tags) and sometimes "JA: ..." (the Japanese original).

Translate every entry. Rules:
1. When JA is given, translate from the Japanese (it is the original); use EN to see where the tags go. Otherwise translate the English.
2. Tags look like <...>. Copy every tag EXCEPT <br> and <wait=...> exactly and in the same order: <name=...>, <name_npc=...>, <page>, <keywait>, <speed=...>, <invalid_touchwait>, <valid_touchwait>, <param...>, <rb...>. Never translate or change what is inside a tag. If the English starts with "<name=...><br>", your line starts with the same.
3. <br> is a line break inside the text box: keep each line at most 16 Chinese characters and put <br> where the Chinese breaks naturally (after punctuation). <wait=N> is a pause: keep it after the sentence it follows when you can, or drop it.
4. Names, places, items and terms in the GLOSSARY must use exactly that rendering. For any other name, pick one transliteration and use it the same way every time.
5. Full-width punctuation: ，。！？、：；. Use …… for "..." or "…", 「」 for quotes, 『』 for titles (\`\`Title'' becomes 『Title』). The moogle verbal tic "kupo" is 庫啵. Leave no English words except HP, MP, ATK and similar abbreviations.
6. Natural spoken Chinese that fits the speaker; do not add or drop content.

Write ${DIR}/out/${name}.txt with the Write tool: one line per entry, in order, formatted "N<TAB>translation" (a real tab between the number and the translation), nothing else. Every N must appear exactly once and a translation must never contain a tab or a line break.
Finally return the number of lines you wrote.`
const names = args.names
const results = await parallel(names.map(n => () =>
  agent(prompt(n), { label: `batch ${n}`, phase: 'Translate', model: 'haiku', schema: DONE })))
return { finished: results.filter(Boolean).length, of: names.length }
