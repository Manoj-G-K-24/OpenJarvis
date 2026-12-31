import { describe, expect, it, vi, beforeEach } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router';

vi.mock('../../lib/api', () => ({
  checkHealth: vi.fn(async () => true),
  fetchServerInfo: vi.fn(async () => ({
    model: 'qwen2.5:1.5b',
    agent: 'simple',
    engine: 'ollama',
    assistant_name: 'Jarvis',
    silence_seconds: 1.8,
  })),
  fetchSpeechHealth: vi.fn(async () => ({ available: true })),
  fetchTtsHealth: vi.fn(async () => ({ available: true })),
  transcribeAudio: vi.fn(async () => ({ text: 'What is your name?' })),
  synthesizeSpeech: vi.fn(async () => new Blob([new Uint8Array(4)], { type: 'audio/wav' })),
}));

import { VedicInterface } from './VedicInterface';
import { MantraPortal } from './MantraPortal';
import { isSleepPhrase } from './useVedicVoice';

describe('isSleepPhrase', () => {
  it('matches go to sleep and that\'s all case-insensitively', () => {
    expect(isSleepPhrase('Go to sleep')).toBe(true);
    expect(isSleepPhrase('Okay, go to sleep.')).toBe(true);
    expect(isSleepPhrase("That's all")).toBe(true);
    expect(isSleepPhrase('thats all thanks')).toBe(true);
    expect(isSleepPhrase('What time is it?')).toBe(false);
    expect(isSleepPhrase('')).toBe(false);
  });
});

describe('MantraPortal', () => {
  it('renders rotating Sanskrit mantra spirals and state classes without separate chakra overlay', () => {
    const idleHtml = renderToStaticMarkup(
      <MantraPortal state="idle" projection="sudarshana" assistantName="Jarvis" />,
    );
    expect(idleHtml).toContain('hud-state-idle');
    expect(idleHtml).toContain('mantra-spiral-cw');
    expect(idleHtml).toContain('mantra-spiral-ccw');
    expect(idleHtml).toContain('ॐ नमो भगवते वासुदेवाय');
    expect(idleHtml).toContain('krishna.webp');

    const thinkingHtml = renderToStaticMarkup(
      <MantraPortal state="thinking" projection="vishvarupa" assistantName="Jarvis" />,
    );
    expect(thinkingHtml).toContain('hud-state-thinking');
    expect(thinkingHtml).toContain('vishvarupa.webp');

    const listeningHtml = renderToStaticMarkup(
      <MantraPortal state="listening" projection="sudarshana" assistantName="Jarvis" />,
    );
    expect(listeningHtml).toContain('hud-state-listening');
    expect(listeningHtml).toContain('hud-listen-ripple');

    const speakingHtml = renderToStaticMarkup(
      <MantraPortal state="speaking" projection="sudarshana" assistantName="Jarvis" />,
    );
    expect(speakingHtml).toContain('hud-state-speaking');
    expect(speakingHtml).toContain('hud-speak-ripple');
  });
});

describe('VedicInterface', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('matches code.html elements while excluding fake readings and Stark-class text', () => {
    const html = renderToStaticMarkup(
      <MemoryRouter>
        <VedicInterface />
      </MemoryRouter>,
    );
    expect(html).toContain('Sudarshana Core');
    expect(html).toContain('Vishvarupa Form');
    expect(html).toContain('Transmit');
    expect(html).toContain('LOCAL • 127.0.0.1');
    expect(html).toContain('Mute microphone');
    // Both cross-fade background layers are rendered for smooth 0.6s transition
    expect(html).toContain('vishvarupa.webp');
    expect(html).toContain('krishna.webp');
    expect(html).not.toContain('Stark-class');
    expect(html).not.toContain('STARK-CLASS');
    expect(html).not.toContain('LATENCY: 12MS');
    expect(html).not.toContain('99.8%');
    expect(html).not.toContain('System Scan');
    expect(html).not.toContain('Briefing Mode');
    expect(html).not.toContain('Lock Perimeter');
  });
});
