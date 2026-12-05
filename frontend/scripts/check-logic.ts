/**
 * Quick checks for the pure playback logic (no test framework needed).
 * Run with: npm run check:logic   (Node 24 runs TypeScript directly)
 */
import assert from 'node:assert/strict';
import { buildQueue, chunkText, startIndexFor, type QueueOptions } from '../src/player/queue.ts';
import { SpeakerVoiceMap, bestVoice, langTag, voiceGender, type VoiceLike } from '../src/player/voices.ts';
import { cleanOverrides, genderWithOverrides as effectiveGender, speakerKey } from '../src/player/speakerRules.ts';
import type { Segment } from '../src/types.ts';

let passed = 0;
function test(name: string, fn: () => void) {
  fn();
  passed++;
  console.log(`ok - ${name}`);
}

function seg(id: string, lang: string, kind: Segment['kind'], text = `text ${id}`, speaker: string | null = null): Segment {
  return { id, text, lang, kind, style: 'regular', speaker, gender: null, rects: [], block: 0 };
}

const page: Segment[] = [
  seg('h', 'en', 'heading', 'Lesson 1'),
  seg('s1', 'fr', 'speaker', 'Marc:'),
  seg('f1', 'fr', 'text', 'Bonjour !', 'Marc'),
  seg('p1', 'fr', 'phonetic', 'bohN-zhoohr'),
  seg('e1', 'en', 'text', 'Hello!', 'Marc'),
  seg('blank', 'en', 'text', '   '),
];
const opts = (o: Partial<QueueOptions> = {}): QueueOptions => ({ mode: 'all', baseLang: 'en', targetLang: 'fr', readPhonetics: false, ...o });
const ids = (q: Segment[]) => q.map((s) => s.id);

test('queue: everything skips speaker labels, phonetics and blanks', () => {
  assert.deepEqual(ids(buildQueue(page, opts())), ['h', 'f1', 'e1']);
});
test('queue: phonetics included when enabled', () => {
  assert.deepEqual(ids(buildQueue(page, opts({ readPhonetics: true }))), ['h', 'f1', 'p1', 'e1']);
});
test('queue: target-only and base-only modes', () => {
  assert.deepEqual(ids(buildQueue(page, opts({ mode: 'target' }))), ['f1']);
  assert.deepEqual(ids(buildQueue(page, opts({ mode: 'base' }))), ['h', 'e1']);
});
test('queue: region tags compare by primary language', () => {
  assert.deepEqual(ids(buildQueue([seg('x', 'fr-CA', 'text')], opts({ mode: 'target' }))), ['x']);
});
test('startIndexFor: skipped segment starts at the next playable one', () => {
  const q = buildQueue(page, opts());
  assert.equal(startIndexFor(page, q, 's1'), 1); // speaker label -> f1
  assert.equal(startIndexFor(page, q, 'p1'), 2); // phonetic -> e1
  assert.equal(startIndexFor(page, q, 'blank'), -1);
  assert.equal(startIndexFor(page, q, 'nope'), -1);
});

test('chunkText: short text is one chunk', () => {
  assert.deepEqual(chunkText('  Bonjour   tout le monde. '), ['Bonjour tout le monde.']);
  assert.deepEqual(chunkText('   '), []);
});
test('chunkText: long text splits at sentences, all chunks <= 180', () => {
  const s = 'This is a sentence that is about sixty characters long, roughly. ';
  const text = s.repeat(8);
  const chunks = chunkText(text);
  assert.ok(chunks.length > 1);
  for (const c of chunks) assert.ok(c.length <= 180, `chunk too long: ${c.length}`);
  assert.equal(chunks.join(' '), text.trim());
  for (const c of chunks) assert.ok(c.endsWith('.'), `should end at a sentence: "${c}"`);
});
test('chunkText: one long sentence splits at commas, then spaces', () => {
  const clause = 'un deux trois quatre cinq six sept huit neuf dix onze douze';
  const text = Array.from({ length: 6 }, () => clause).join(', ') + '.';
  const chunks = chunkText(text);
  for (const c of chunks) assert.ok(c.length <= 180);
  assert.equal(chunks.join(' '), text);
  const words = 'mot '.repeat(120).trim();
  const wc = chunkText(words);
  for (const c of wc) assert.ok(c.length <= 180);
  assert.equal(wc.join(' '), words);
  const noSpaces = 'x'.repeat(400);
  assert.equal(chunkText(noSpaces).join(''), noSpaces);
});

const v = (name: string, lang: string): VoiceLike => ({ name, lang, voiceURI: name, localService: true, default: false });
const voices = [
  v('Microsoft Hortense - French (France)', 'fr-FR'),
  v('Microsoft Paul - French (France)', 'fr-FR'),
  v('Microsoft Denise Online (Natural) - French (France)', 'fr-FR'),
  v('Microsoft Henri Online (Natural) - French (France)', 'fr-FR'),
  v('Microsoft Zira - English (United States)', 'en-US'),
  v('Google UK English Female', 'en-GB'),
  v('Google UK English Male', 'en-GB'),
];

test('langTag maps codes to BCP-47', () => {
  assert.equal(langTag('fr'), 'fr-FR');
  assert.equal(langTag('en'), 'en-US');
  assert.equal(langTag('pt'), 'pt');
});
test('bestVoice prefers natural/online voices and honours the saved choice', () => {
  assert.equal(bestVoice(voices, 'fr')?.name, 'Microsoft Denise Online (Natural) - French (France)');
  assert.equal(bestVoice(voices, 'fr', 'Microsoft Paul - French (France)')?.name, 'Microsoft Paul - French (France)');
  assert.equal(bestVoice(voices, 'de'), null);
});
test('voiceGender recognises known names', () => {
  assert.equal(voiceGender(voices[0]!, 'fr'), 'f');
  assert.equal(voiceGender(voices[1]!, 'fr'), 'm');
  assert.equal(voiceGender(voices[5]!, 'en'), 'f');
  assert.equal(voiceGender(voices[6]!, 'en'), 'm');
  assert.equal(voiceGender(v('Amelie', 'fr-CA'), 'fr'), 'f');
});
test('speakers get distinct, stable voices', () => {
  const map = new SpeakerVoiceMap<VoiceLike>();
  const ctx = { voices, defaultVoice: bestVoice(voices, 'fr') };
  const marc = map.pick('Marc', 'm', 'fr', ctx);
  const luc = map.pick('Luc', 'm', 'fr', ctx);
  const claire = map.pick('Claire', 'f', 'fr', ctx);
  assert.equal(marc.voice?.name.includes('Henri'), true); // natural voice first
  assert.equal(luc.voice?.name.includes('Paul'), true); // second male gets the other voice
  assert.equal(voiceGender(claire.voice!, 'fr'), 'f');
  assert.deepEqual(map.pick('Marc', 'm', 'fr', ctx), marc); // stable
  const third = map.pick('Jean', 'm', 'fr', ctx); // voices exhausted -> shared voice, different pitch
  const sharing = [marc, luc].filter((p) => p.voice === third.voice);
  assert.ok(sharing.length > 0 && sharing.every((p) => p.pitch !== third.pitch));
});
test('no gendered voice: default voice with gender pitch', () => {
  const map = new SpeakerVoiceMap<VoiceLike>();
  const def = v('Generic Voice', 'it-IT');
  assert.deepEqual(map.pick('Marco', 'm', 'it', { voices: [def], defaultVoice: def }), { voice: def, pitch: 0.8 });
  assert.deepEqual(map.pick('Giulia', 'f', 'it', { voices: [def], defaultVoice: def }), { voice: def, pitch: 1.2 });
  assert.notEqual(map.pick('Paolo', 'm', 'it', { voices: [def], defaultVoice: def }).pitch, 0.8);
});

test('speaker overrides: user choice wins, names match loosely, bad data ignored', () => {
  assert.equal(speakerKey(' Madame Durand: '), 'madame durand');
  const o = cleanOverrides({ Alex: 'f', Bad: 'x', '': 'm', 'Marc:': 'm', n: 3 });
  assert.deepEqual(o, { alex: 'f', marc: 'm' });
  assert.equal(effectiveGender('ALEX', null, o), 'f'); // no clue from the parser, user said female
  assert.equal(effectiveGender('Marc', 'f', o), 'm'); // user corrects a wrong guess
  assert.equal(effectiveGender('Sophie', 'f', o), 'f'); // no override: the parser's guess
  assert.equal(effectiveGender(null, 'm', o), 'm');
  assert.deepEqual(cleanOverrides('not an object'), {});
});

console.log(`\n${passed} checks passed`);
