// Parse without evaluating the PR. Only static, unambiguous titles are accepted.
const fs = require('node:fs');
const crypto = require('node:crypto');
const src = fs.readFileSync('input','utf8');
const tree = require('@babel/parser').parse(src,{
  sourceType:'unambiguous', plugins:['typescript','jsx']
});
const cases = [];
function walk(n, parents) {
  if (!n || typeof n !== 'object') return;
  if (n.type === 'CallExpression') {
    let fn = n.callee;
    while (fn.type === 'MemberExpression') fn = fn.object;
    if (['test','it','describe'].includes(fn.name)) {
      const title = n.arguments[0];
      if (title?.type !== 'StringLiteral') throw Error('dynamic title');
      const names = [...parents,title.value];
      if (fn.name === 'describe') parents = names;
      else cases.push([names.join(' '), n.loc.start.line,
        crypto.createHash('sha256').update(src.slice(n.start,n.end)).digest('hex')]);
    }
  }
  for (const child of Object.values(n)) walk(child,parents);
}
walk(tree,[]);
process.stdout.write(JSON.stringify(cases));
