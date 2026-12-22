import {readFileSync} from 'node:fs';
const {id,stage,payload,artifact}=JSON.parse(readFileSync(0,'utf8'));
const reply={id};
if(stage==='bid') Object.assign(reply,{decision:'bid',confidence:0.86});
if(stage==='execute') reply.artifact=payload.source.replace(' > limit',' >= limit');
if(stage==='review') reply.comment=artifact.includes('>= limit')?'Includes equality. Check the adjacent values.':'Equality is missing.';
console.log(JSON.stringify(reply));
