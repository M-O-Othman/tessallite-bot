export function icon(name){
  return `<svg class="ui-icon" aria-hidden="true" focusable="false"><use href="/static/controls.svg#${name}"/></svg>`;
}

export function iconButton(button,name,label=button.textContent.trim()){
  button.title=label;
  button.setAttribute('aria-label',label);
  button.classList.add('icon-control');
  button.innerHTML=icon(name);
}
