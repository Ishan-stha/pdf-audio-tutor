/**
 * Quick checks for the pure playback logic (no test framework needed).
 * Run with: npm run check:logic   (Node 24 runs TypeScript directly)
 */
import assert from 'node:assert/strict';
import { buildQueue, chunkText, startIndexFor, type QueueOptions } from '../src/player/queue.ts';
import {
  SpeakerVoiceMap,
  bestVoice,
  characterGenderBesides,
  langTag,
  voiceGender,
  type VoiceLike,
} from '../src/player/voices.ts';
import { cleanOverrides, genderWithOverrides as effectiveGender, speakerKey } from '../src/player/speakerRules.ts';
import {
  LruMap,
  audioKey,
  cleanNeuralSettings,
  filenameFromDisposition,
  neuralParts,
  parsePageRange,
  pickNeuralVoice,
  upcoming,
  type TtsVoice,
} from '../src/player/neural.ts';
import { groupSegments } from '../src/player/groups.ts';
import { isShadowLine, isShadowTimes, shadowPauseMs, shadowStep } from '../src/player/shadow.ts';
import { pickViewPage, visibleFraction } from '../src/player/viewport.ts';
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
test('a character of unknown gender gets the other gender than the narrator voice', () => {
  assert.equal(characterGenderBesides(voices[0]!, 'fr'), 'm'); // narrator Denise
  assert.equal(characterGenderBesides(voices[1]!, 'fr'), 'f'); // narrator Paul
  assert.equal(characterGenderBesides(v('Voice 3', 'fr-FR'), 'fr'), null); // narrator gender unknown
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

// ---------------------------------------------------------------- neural voices (Piper)

const tv = (id: string, lang: string, gender: 'f' | 'm', isDefault = false, installed = true): TtsVoice => ({
  id, name: id, lang, gender, quality: 'medium', license: 'CC0', source: '', size_bytes: 1,
  default: isDefault, installed, install: { state: installed ? 'installed' : 'idle', received: 0, total: 0, error: null },
});
const catalog = [
  tv('fr-f', 'fr', 'f', true), tv('fr-m', 'fr', 'm', true), tv('fr-m2', 'fr', 'm'),
  tv('en-f', 'en', 'f', true), tv('en-m', 'en', 'm', true), tv('only-it', 'it', 'm', true),
];

// Same cases as test_pick_voice in backend/tests/test_export.py: the export must use the player's voices.
test('neural: voice by gender, narrator for other lines, defaults and fallbacks', () => {
  const id = (v: TtsVoice | null) => v?.id ?? null;
  const prefs = { fr: { f: null, m: 'fr-m2', narrator: 'm' as const } };
  assert.equal(id(pickNeuralVoice('fr', 'f', {}, catalog)), 'fr-f');
  assert.equal(id(pickNeuralVoice('fr-FR', 'm', prefs, catalog)), 'fr-m2');
  assert.equal(id(pickNeuralVoice('fr', null, prefs, catalog)), 'fr-m2'); // narrator is male here
  assert.equal(id(pickNeuralVoice('en', null, {}, catalog)), 'en-f'); // narrator defaults to female
  const bad = { fr: { f: 'en-f', m: 'nope', narrator: 'f' as const } };
  assert.equal(id(pickNeuralVoice('fr', 'f', bad, catalog)), 'fr-f'); // other language -> default
  assert.equal(id(pickNeuralVoice('fr', 'm', bad, catalog)), 'fr-m'); // unknown -> default
  assert.equal(id(pickNeuralVoice('it', 'f', {}, catalog)), 'only-it'); // no female voice: the other gender
  assert.equal(pickNeuralVoice('de', 'f', {}, catalog), null);
  // A character of unknown gender never gets the narrator's voice (PER-43).
  assert.equal(id(pickNeuralVoice('fr', null, {}, catalog, true)), 'fr-m'); // narrator female -> male
  assert.equal(id(pickNeuralVoice('fr', null, prefs, catalog, true)), 'fr-f'); // narrator male -> female
});
test('neural: saved settings are cleaned', () => {
  assert.deepEqual(cleanNeuralSettings(null), { engine: 'browser', voices: {} });
  assert.deepEqual(cleanNeuralSettings({ engine: 'neural', voices: { 'FR-ca': { f: 'x', m: 3, narrator: 'm' }, en: 'bad' } }), {
    engine: 'neural',
    voices: { fr: { f: 'x', m: null, narrator: 'm' } },
  });
  assert.equal(cleanNeuralSettings({ engine: 'cloud' }).engine, 'browser');
});
test('neural: whole segments are one request unless over the server limit', () => {
  assert.deepEqual(neuralParts('  Bonjour\n tout  le monde. ', 2000), ['Bonjour tout le monde.']);
  assert.deepEqual(neuralParts('   ', 2000), []);
  const long = 'Une phrase de test assez longue. '.repeat(10);
  const parts = neuralParts(long, 100);
  assert.ok(parts.length > 1 && parts.every((p) => p.length <= 100));
  assert.equal(audioKey('v', ' a  b '), audioKey('v', 'a b'));
  assert.notEqual(audioKey('v', 'a'), audioKey('w', 'a'));
});
test('neural: preload window is the next lines of the queue', () => {
  const q = ['a', 'b', 'c', 'd', 'e'].map((x) => seg(x, 'fr', 'text'));
  assert.deepEqual(ids(upcoming(q, 'a', 3)), ['b', 'c', 'd']);
  assert.deepEqual(ids(upcoming(q, 'd', 3)), ['e']);
  assert.deepEqual(ids(upcoming(q, 'e', 3)), []);
});
test('neural: LRU map evicts least recently used and reports it', () => {
  const evicted: string[] = [];
  const m = new LruMap<number>(2, (_, k) => evicted.push(k));
  m.set('a', 1);
  m.set('b', 2);
  assert.equal(m.get('a'), 1); // a is now the most recent
  m.set('c', 3);
  assert.deepEqual(evicted, ['b']);
  assert.deepEqual(m.keys(), ['a', 'c']);
  m.clear();
  assert.deepEqual(evicted, ['b', 'a', 'c']);
  assert.equal(m.size, 0);
});
test('export: page range checks match the server', () => {
  assert.deepEqual(parsePageRange('2', ' 4 ', 5, 10), { first: 2, last: 4 });
  const cases: [string, string, string][] = [['0', '2', 'start at 1'], ['3', '2', 'after'], ['1', '6', '5 pages'], ['1', '5', 'at most 3'], ['x', '2', 'whole']];
  for (const [a, b, msg] of cases) {
    const r = parsePageRange(a, b, 5, 3);
    assert.ok('error' in r && r.error.includes(msg), `${a}-${b}: ${JSON.stringify(r)}`);
  }
  assert.equal(filenameFromDisposition(`attachment; filename="Lecon p1-2.mp3"; filename*=UTF-8''Le%C3%A7on%20p1-2.mp3`, 'x'), 'Leçon p1-2.mp3');
  assert.equal(filenameFromDisposition('attachment; filename="a.mp3"', 'x'), 'a.mp3');
  assert.equal(filenameFromDisposition(null, 'x.mp3'), 'x.mp3');
});

test('shadowing: target-language lines only, N plays, pause sized to the line', () => {
  assert.equal(isShadowLine({ kind: 'text', lang: 'fr' }, 'fr'), true);
  assert.equal(isShadowLine({ kind: 'text', lang: 'fr-FR' }, 'fr'), true);
  assert.equal(isShadowLine({ kind: 'text', lang: 'en' }, 'fr'), false); // translations play normally
  assert.equal(isShadowLine({ kind: 'heading', lang: 'fr' }, 'fr'), false);
  assert.equal(isShadowLine({ kind: 'phonetic', lang: 'fr' }, 'fr'), false);
  assert.equal(shadowStep(0, true, 1, 2000), null); // off
  assert.equal(shadowStep(2, false, 1, 2000), null); // not a French line
  assert.deepEqual(shadowStep(2, true, 1, 2000), { again: true, pauseMs: 2900 }); // first of two plays
  assert.deepEqual(shadowStep(2, true, 2, 2000), { again: false, pauseMs: 2900 }); // done: pause, then next line
  assert.equal(shadowStep(1, true, 1, 2000)?.again, false);
  assert.equal(shadowPauseMs(100), 1500); // short "Oui." still gets time to answer
  assert.equal(shadowPauseMs(60000), 15000); // capped
  assert.equal(shadowPauseMs(NaN), 1500);
  assert.equal(isShadowTimes(2), true);
  assert.equal(isShadowTimes(5), false);
});

test('page in view: the page filling most of the screen, steady between two pages', () => {
  // Visible band 56..800 (header above, player bar below); pages 1000px tall with 16px gaps.
  const box = (index: number, top: number, height = 1000) => ({ index, top, bottom: top + height });
  assert.equal(visibleFraction(box(0, 56), 56, 800), 1);
  assert.equal(visibleFraction(box(0, -2000), 56, 800), 0);
  assert.equal(visibleFraction(box(0, 100, 300), 56, 800), 1); // a short page fully on screen
  // Page 1 covers most of the screen.
  assert.equal(pickViewPage([box(0, -800), box(1, 216)], 0, 56, 800), 1);
  // About half and half: keep the current page instead of flickering.
  assert.equal(pickViewPage([box(0, -560), box(1, 456)], 0, 56, 800), 0); // 52% vs 46%;
  assert.equal(pickViewPage([box(0, -575), box(1, 441)], 1, 56, 800), 1);
  // Ties go to the earlier page when there is no current page on screen.
  assert.equal(pickViewPage([box(4, 60, 300), box(3, 400, 300)], null, 56, 800), 3);
  // A page the reader jumped to stays chosen at the end of the book, where it cannot reach the top.
  assert.equal(pickViewPage([box(8, 60, 300), box(9, 376, 300)], 9, 56, 800), 9);
  // Nothing on screen.
  assert.equal(pickViewPage([box(0, 2000)], 0, 56, 800), null);
  assert.equal(pickViewPage([], 0, 56, 800), null);
});

// ---------------------------------------------------------------- phrase cards

const inGroup = (group: number | null, ...segs: Segment[]) => segs.map((s) => ({ ...s, group }));
/** "a" for a single line, "[a b]" for a card */
const layout = (segs: Segment[]) =>
  groupSegments(segs).map((it) => (it.type === 'line' ? it.seg.id : `[${it.lines.map((l) => l.seg.id).join(' ')}]`));
const roles = (segs: Segment[]) => groupSegments(segs).flatMap((it) => (it.type === 'card' ? it.lines.map((l) => l.role) : ['line']));
const phrase = (n: number) => [seg(`f${n}`, 'fr', 'text'), seg(`p${n}`, 'fr', 'phonetic'), seg(`e${n}`, 'en', 'text')];

test('cards: one group is one card, null or missing group stays a line', () => {
  assert.deepEqual(layout([seg('h', 'en', 'heading'), ...inGroup(0, ...phrase(1)), ...inGroup(null, seg('x', 'en', 'text'))]), ['h', '[f1 p1 e1]', 'x']);
  assert.deepEqual(layout(phrase(1)), ['f1', 'p1', 'e1']); // older server: no field
  assert.deepEqual(layout(inGroup(null, ...phrase(1))), ['f1', 'p1', 'e1']);
  assert.deepEqual(layout([]), []);
});
test('cards: neighbours stay separate and the order never changes', () => {
  assert.deepEqual(layout([...inGroup(1, ...phrase(1)), ...inGroup(2, ...phrase(2))]), ['[f1 p1 e1]', '[f2 p2 e2]']);
  // The same number again after another line is not expected, but must not move lines.
  const odd = [...inGroup(1, ...phrase(1)), seg('x', 'en', 'text'), ...inGroup(1, ...phrase(2))];
  assert.deepEqual(layout(odd), ['[f1 p1 e1]', 'x', '[f2 p2 e2]']);
  assert.deepEqual(groupSegments(odd).flatMap((it) => (it.type === 'card' ? it.lines.map((l) => l.seg) : [it.seg])), odd);
});
test('cards: roles of the lines, also in dialogues and incomplete groups', () => {
  assert.deepEqual(roles(inGroup(1, ...phrase(1))), ['phrase', 'guide', 'meaning']);
  const [f, p, e] = phrase(1) as [Segment, Segment, Segment];
  const mark = seg('g', 'en', 'text', 'f, pl');
  assert.deepEqual(roles(inGroup(1, f, mark, p, e)), ['phrase', 'mark', 'guide', 'meaning']);
  assert.deepEqual(roles(inGroup(1, f, { ...mark, text: 'e' }, p, e)), ['phrase', 'mark', 'guide', 'meaning']); // "grand(e)"
  assert.deepEqual(roles(inGroup(1, f, { ...f, id: 'f2' }, p, e, { ...e, id: 'e2' })), ['phrase', 'phrase', 'guide', 'meaning', 'meaning']);
  assert.deepEqual(roles(inGroup(1, f, p)), ['phrase', 'guide']);
  assert.deepEqual(roles(inGroup(1, f, e)), ['phrase', 'meaning']); // no guide
  assert.deepEqual(layout(inGroup(1, f)), ['f1']); // nothing to join
});

console.log(`\n${passed} checks passed`);
