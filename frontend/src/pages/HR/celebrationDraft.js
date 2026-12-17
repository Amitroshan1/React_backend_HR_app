export const tenure = years => years + (years === 1 ? ' year' : ' years');

export function occasion(person) {
  if (!person.birthday) return 'work anniversary';
  return person.years ? 'birthday and work anniversary' : 'birthday';
}

export function personalize(text, person) {
  const fields = { name: person.name, occasion: occasion(person), years: tenure(person.years) };
  return text.replace(/\{(name|occasion|years)\}/g, (_, key) => fields[key]);
}

export function draftFor(people) {
  const birthdays = people.every(p => p.birthday);
  const anniversaries = people.every(p => p.years);
  const lines = ['Hi {name},', ''];
  if (birthdays) lines.push('Happy birthday! Wishing you a wonderful day and a year full of good things.');
  if (anniversaries) lines.push('Congratulations on completing {years} with us! Thank you for everything you bring to the team.');
  if (!birthdays && !anniversaries) lines.push('Happy {occasion}! We’re so glad you’re part of the team. Wishing you a wonderful year ahead.');
  const render = text => people.length === 1 ? personalize(text, people[0]) : text;
  return { subject: render('Happy {occasion}!'), message: render(lines.join('\n')) };
}
