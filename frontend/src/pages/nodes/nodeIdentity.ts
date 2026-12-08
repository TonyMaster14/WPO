// Prefer an explicit flag in the name; otherwise infer only from known location
// words, never from a generic TLD or IP. Unknown names get a neutral server icon.
export function nodeIdentity(name?: string) {
  const title = name || '';
  const explicit = title.match(/[\u{1F1E6}-\u{1F1FF}]{2}/u)?.[0];
  if (explicit) return { flag: explicit, name: title.replace(explicit, '').trim() || title };
  const words = title.toLowerCase().split(/[^\p{L}\p{N}]+/u);
  const known: [string, string[]][] = [
    ['🇷🇺', ['russia', 'russian', 'moscow', 'moskow', 'msk', 'novosibirsk', 'nsk', 'россия', 'москва', 'мск', 'новосибирск', 'нск']],
    ['🇫🇮', ['finland', 'finnish', 'helsinki', 'финляндия', 'хельсинки']],
    ['🇩🇪', ['germany', 'frankfurt', 'berlin', 'германия', 'франкфурт', 'берлин']],
    ['🇸🇪', ['sweden', 'stockholm', 'швеция', 'стокгольм']],
    ['🇳🇱', ['netherlands', 'holland', 'amsterdam', 'нидерланды', 'амстердам']],
    ['🇫🇷', ['france', 'paris', 'франция', 'париж']],
    ['🇬🇧', ['london', 'uk', 'англия', 'лондон']],
    ['🇺🇸', ['usa', 'us', 'сша']],
    ['🇪🇪', ['estonia', 'tallinn', 'эстония', 'таллин']],
    ['🇵🇱', ['poland', 'warsaw', 'польша', 'варшава']],
    ['🇳🇴', ['norway', 'oslo', 'норвегия', 'осло']],
    ['🇨🇭', ['switzerland', 'zurich', 'швейцария', 'цюрих']],
  ];
  const flag = known.find(([, aliases]) => words.some((word) => aliases.includes(word)))?.[0];
  return { flag, name: title };
}
