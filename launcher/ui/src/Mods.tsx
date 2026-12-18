import { useState, type ReactElement } from 'react';
import { api, type Mod, type State } from './bridge';

// Game settings > Mods: the mods of this copy of Freedom Unite (docs/21-mods.md), added from a .zip, each on or off. The
// list's order is the order they apply in: where two change the same thing, the lower one wins.
export function ModsSection({ state, onState, say, toggle }: {
  state: State;
  onState: (s: State) => void;
  say: (text: string) => void;
  toggle: (props: { on: boolean; onToggle: () => void; label: string }) => ReactElement;
}) {
  const [removing, setRemoving] = useState('');
  const [adding, setAdding] = useState(false);
  const mods = state.mods ?? [];

  const run = (mode: 'add' | 'on' | 'off' | 'up' | 'remove', id?: string) => api.mhf_mods(mode, id).then((r) => {
    onState(r.state);
    if (r.error) say(r.error);
    return r;
  });
  const add = () => {
    setAdding(true);
    run('add').then((r) => { if (r.picked && !r.error) say(`${r.name} added`); }).finally(() => setAdding(false));
  };
  const about = (m: Mod) => [m.version && `Version ${m.version}`, m.author && `by ${m.author}`].filter(Boolean).join(' ');

  return (
    <>
      <div className="srow">
        <div className="slabel">
          <b>Add a mod</b>
          <span className="prose">Choose a mod's .zip. Changes apply the next time the game starts; your copy of the game is never modified. Online, play with hunters who use the same mods.</span>
          {state.modsDataInstall && mods.length > 0 && (
            <span className="prose">This copy has the game's own data install on its memory stick. Mods that replace files may have no effect until you delete it.</span>
          )}
        </div>
        <div className="row-actions">
          <button className="ghost mid" onClick={add} disabled={adding}>Add a .zip…</button>
        </div>
      </div>
      {mods.map((m, i) => (
        <div className="srow" key={m.id}>
          <div className="slabel">
            <b>{m.name}</b>
            {about(m) && <span>{about(m)}</span>}
            {m.description && <span className="prose">{m.description}</span>}
            {m.problem && <span className="prose" role="alert">Not applied: {m.problem}</span>}
            {m.conflict && <span className="prose">{m.conflict}</span>}
          </div>
          <div className="row-actions" style={{ alignItems: 'center' }}>
            {removing === m.id ? (
              <>
                <button className="ghost mid danger" onClick={() => run('remove', m.id).then((r) => { setRemoving(''); if (!r.error) say(`${m.name} removed`); })}>Delete the mod</button>
                <button className="ghost mid" onClick={() => setRemoving('')}>Keep it</button>
              </>
            ) : (
              <>
                {i > 0 && <button className="ghost mid" onClick={() => run('up', m.id)} aria-label={`Move ${m.name} up`}>Move up</button>}
                <button className="ghost mid" onClick={() => setRemoving(m.id)} aria-label={`Remove ${m.name}`}>Remove</button>
              </>
            )}
            {toggle({ on: m.enabled, onToggle: () => run(m.enabled ? 'off' : 'on', m.id), label: `Use ${m.name}` })}
          </div>
        </div>
      ))}
    </>
  );
}
