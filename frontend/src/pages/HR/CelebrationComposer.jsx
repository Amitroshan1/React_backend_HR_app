import { useState } from 'react';
import { CalendarClock, Check, Paperclip, Send, X } from 'lucide-react';
import { draftFor, personalize, tenure } from './celebrationDraft';

export function CardPreview({ config, template, person, subject, message }) {
  const [background, color, symbol] = config.styles[template];
  return <div className="cw-preview">
    <div style={{ background, color }}>
      <span aria-hidden>{symbol}</span>
      <h3>{subject}</h3>
      <strong>{person.name}</strong>
    </div>
    <p>{message}</p>
    <footer>
      {config.logo && <img src={'data:image/png;base64,' + config.logo} alt="" />}
      {config.company}
    </footer>
  </div>;
}

export default function CelebrationComposer({ people, config, upcoming, back, submit, busy }) {
  const [draft, setDraft] = useState(() => draftFor(people));
  const [template, setTemplate] = useState('Classic');
  const [index, setIndex] = useState(0);
  const [files, setFiles] = useState([]);
  const [error, setError] = useState('');
  const [later, setLater] = useState(upcoming);
  const [time, setTime] = useState('09:00');
  const person = people[index];
  const bulk = people.length > 1;
  const tokens = ['name', 'occasion', ...(people.every(p => p.years) ? ['years'] : [])];
  const tooLong = people.some(p => personalize(draft.subject, p).length > 180 || personalize(draft.message, p).length > 2000);
  const limit = (config.limit / 1048576).toLocaleString();
  function attach(event) {
    const next = [...files, ...event.target.files];
    event.target.value = '';
    if (next.length > 3 || next.reduce((sum, file) => sum + file.size, 0) > config.limit ||
      next.some(file => !file.size || !/\.(png|jpe?g|pdf)$/i.test(file.name))) {
      setError('Choose up to three PNG, JPG or PDF files within ' + limit + ' MB total.');
      return;
    }
    setFiles(next);
    setError('');
  }
  function send(event) {
    event.preventDefault();
    if (busy || tooLong) return;
    const form = new FormData();
    form.set('recipients', JSON.stringify(people.map(({ id, date, email }) => ({ id, date, email }))));
    form.set('template', template);
    form.set('subject', draft.subject.trim());
    form.set('message', draft.message.trim());
    if (later) form.set('time', time);
    files.forEach(file => form.append('files', file));
    submit(form);
  }
  return <form onSubmit={send}>
    <div className="cw-split">
      <fieldset disabled={busy}>
        {bulk ? <div className="cw-note"><b>{people.length} private emails</b>
          <small>Each person receives a separate email with the same attachments. Use {tokens.map(key => '{' + key + '}').join(', ')} to personalise it.</small>
        </div> : <div className="cw-person"><b>{person.name}</b><small>{person.email}</small>
          <span>{[person.birthday && 'Birthday', person.years > 0 && tenure(person.years)].filter(Boolean).join(' · ')} · {person.date}</span></div>}
        <div className="cw-designs" role="group" aria-label="Card design">
          {Object.entries(config.styles).map(([name, [background, color, symbol]]) =>
            <button key={name} type="button" aria-pressed={template === name} onClick={() => setTemplate(name)}>
              <span style={{ background, color }}>{symbol}</span>{name}</button>)}
        </div>
        <label>Subject<input required maxLength={180} value={draft.subject}
          onChange={e => setDraft({ ...draft, subject: e.target.value })} /></label>
        <label>Message<textarea required rows={5} maxLength={2000} value={draft.message}
          onChange={e => setDraft({ ...draft, message: e.target.value })} /></label>
        <label className="cw-file"><Paperclip size={16} /> Attach files
          <input type="file" multiple accept=".png,.jpg,.jpeg,.pdf" onChange={attach} />
          <small>PNG, JPG, PDF · 3 files · {limit} MB total</small>
        </label>
        {files.map((file, i) => <div className="cw-line" key={i}><span>{file.name}</span>
          <button type="button" aria-label={'Remove ' + file.name} onClick={() => { setFiles(files.filter((_, n) => n !== i)); setError(''); }}><X size={14} /></button>
        </div>)}
        {error && <small role="alert">{error}</small>}
        {tooLong && <small role="alert">Shorten the personalised subject or message.</small>}
        <div className="cw-time">
          <label><input type="checkbox" checked={later} disabled={upcoming} onChange={e => setLater(e.target.checked)} />
            Schedule on {bulk ? 'each celebration date' : person.date} (IST)</label>
          {later && <input aria-label="Send time in India" type="time" required value={time} onChange={e => setTime(e.target.value)} />}
        </div>
      </fieldset>
      <aside>
        <div className="cw-line"><b>Live preview</b>{!bulk && <Check size={17} />}</div>
        {bulk && <select aria-label="Preview recipient" value={index} onChange={e => setIndex(Number(e.target.value))}>
          {people.map((p, i) => <option key={i} value={i}>{p.name} · {p.date} · {p.email}</option>)}
        </select>}
        <CardPreview config={config} template={template} person={person}
          subject={personalize(draft.subject.trim(), person)} message={personalize(draft.message.trim(), person)} />
      </aside>
    </div>
    <footer className="cw-footer">
      <button type="button" onClick={back} disabled={busy}>Cancel</button>
      <button className="cw-primary" disabled={busy || !!error || tooLong || !draft.subject.trim() || !draft.message.trim()}>
        {later ? <CalendarClock size={16} /> : <Send size={16} />}
        {busy ? 'Saving…' : (later ? 'Schedule wishes' : 'Send wishes') + (bulk ? ' (' + people.length + ')' : '')}
      </button>
    </footer>
  </form>;
}
