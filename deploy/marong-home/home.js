// 처음 열 때만 대화 창을 바로 연다. 대화 창에서 돌아오면 버튼으로 다시 연다.
let first = true;
try { first = !sessionStorage.getItem('opened'); sessionStorage.setItem('opened', '1'); } catch (_) {}
if (first) location.href = '/chat/';
