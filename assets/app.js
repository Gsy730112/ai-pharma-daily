(function(){
  var q=document.getElementById('q'), cards=[].slice.call(document.querySelectorAll('.edition'));
  var year='all', btns=[].slice.call(document.querySelectorAll('.pill[data-year]'));
  function apply(){
    var s=(q?q.value:'').trim().toLowerCase(), shown=0;
    cards.forEach(function(c){
      var okYear=(year==='all'||c.dataset.date.indexOf(year)===0);
      var okText=(!s||(c.dataset.text||'').toLowerCase().indexOf(s)>=0);
      var ok=okYear&&okText; c.style.display=ok?'':'none'; if(ok)shown++;
    });
    var e=document.getElementById('empty'); if(e) e.style.display=shown?'none':'block';
  }
  btns.forEach(function(b){b.onclick=function(){
    btns.forEach(function(x){x.classList.remove('on')}); b.classList.add('on');
    year=b.dataset.year; apply();
  }});
  if(q) q.addEventListener('input',apply);
  apply();
})();
