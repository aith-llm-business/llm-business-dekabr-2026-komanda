// Сначала убираем совпадающие края. Для очень больших замен выводим блок целиком,
// ограничивая квадратичную работу алгоритма поиска общей подпоследовательности.
function ranges(before,after,separator) {
  let prefix = 0;
  while (prefix<before.length && before[prefix]===after[prefix]) prefix++;
  let n = before.length;
  let m = after.length;
  while (n>prefix && m>prefix && before[n-1]===after[m-1]) {n--;m--;}
  if (prefix===n && prefix===m) return [];
  const block = (i,j,a,b) => ({
    old:before.slice(i,a).join(separator), next:after.slice(j,b).join(separator),
    from:i+1,to:j+1, deleted:a-i, inserted:b-j,
  });
  if (n===prefix || m===prefix || (n-prefix)*(m-prefix)>500000) return [block(prefix,prefix,n,m)];
  const width = m-prefix+1;
  const table = new Uint16Array((n-prefix+1)*width);
  const at = (i,j) => (i-prefix)*width+j-prefix;
  for (let i=n-1;i>=prefix;i--) {
    for (let j=m-1;j>=prefix;j--) {
      const p=at(i,j);
      table[p] = before[i]===after[j] ? 1+table[p+width+1] : Math.max(table[p+1],table[p+width]);
    }
  }
  const blocks=[];
  let i=prefix, j=prefix, a=i, b=j;
  while (i<n && j<m) {
    if (before[i]===after[j]) {
      if (i!==a || j!==b) blocks.push(block(a,b,i,j));
      a=++i;b=++j;
    } else if (table[at(i+1,j)]>=table[at(i,j+1)]) i++;
    else j++;
  }
  if (n!==a || m!==b) blocks.push(block(a,b,n,m));
  return blocks;
}

export function changedBlocks(previous,current) {
  return ranges(previous.split(/\r?\n/), current.split(/\r?\n/), "\n");
}

const words = text=>text.match(/[\p{L}\p{M}]+|\p{N}+|\s+|[^\s]/gu) ?? [];

// Подсвечиваем изменённые слова, включая целые числа, не обрывая совпавшие окончания.
export function changedSpans(text, other) {
  const tokens=words(text);
  // Ограничиваем число DOM-узлов при множестве мелких замен в одном блоке.
  if (tokens.length>2000) return [{text, changed:text!==other}];
  const changes = ranges(tokens,words(other),"");
  let start=0;
  const result=[];
  for (const {from,deleted,old} of changes) {
    if (!deleted) continue;
    if (from-1>start) result.push({text:tokens.slice(start,from-1).join(""),changed:false});
    result.push({text:old,changed:true});
    start=from-1+deleted;
  }
  if (start<tokens.length) result.push({text:tokens.slice(start).join(""),changed:false});
  return result;
}
