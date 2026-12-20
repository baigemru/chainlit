import { submitMessage } from '../../support/testUtils';

/**
 * One thread, many searches: two searches make two topics, the chip follows
 * the agent, the registry counts, and the third search hits the limit.
 *
 * The selectors are the fork's components' contract with this spec, kept in
 * one place so a renamed attribute is one edit rather than a hunt. The fork's
 * own copy (counters, "New chat") is translated, so it is found by attribute
 * and never by text: the same spec has to pass in an en-US and a ru browser.
 * What *is* matched by text is the demo's -- topic titles, the chip's
 * "→ T1 · Смартфон · A1", which the client builds from them -- and that is
 * Russian on every machine.
 */
const SEL = {
  card: (aid: string) => `[data-artifact-card="${aid}"]`,
  anyCard: '[data-artifact-card]',
  chip: '#address-chip',
  chipOpen: '#address-chip [data-chip-open]',
  // The chip's registry, popover or sheet -- not the pinned panel tab, which
  // draws the same component and stays mounted while another tab is on.
  registry:
    '#artifact-registry-popover [data-artifact-registry], #artifact-registry-sheet [data-artifact-registry]',
  counters:
    '#artifact-registry-popover [data-artifact-counters], #artifact-registry-sheet [data-artifact-counters]',
  slotTab: '[data-slot-tab]',
  registryTab: '[data-slot-tab="__artifacts"]',
  registryTabClose: '[data-close-slot="__artifacts"]',
  pinnedRegistry: '[data-slot-id="__artifacts"] [data-artifact-registry]',
  topicSelect: (tid: string) => `[data-topic-select="${tid}"]`,
  limitBar: '#artifact-limit-bar',
  limitBarNewChat: '#artifact-limit-new-chat',
  tab: (aid: string) => `[data-search-results="${aid}"]`
};

const PHOTO = 'cypress/e2e/thread_artifacts/public/thumbs/phone-1.svg';

function login() {
  cy.visit('/');
  cy.get("input[name='email']").type('demo');
  cy.get("input[name='password']").type('demo');
  cy.get("button[type='submit']").click();
  cy.get('#chat-input').should('exist');
}

function sendPhoto(text: string) {
  cy.get("[id='#upload-drop-input']").selectFile(PHOTO, { force: true });
  // An image attachment renders as a thumbnail, without its file name.
  cy.get('#attachments').children().should('have.length', 1);
  submitMessage(text);
}

/** The flash layer exists only while the chip is flashing; `''` when not. */
function chipFlash() {
  return cy
    .get(SEL.chip)
    .then(
      ($chip) => $chip.find('[data-chip-flash]').attr('data-chip-flash') ?? ''
    );
}

describe('Thread artifacts', () => {
  it('keeps two searches as two topics, one card each, up to the limit', () => {
    login();

    // Two searches, so the third one is the limit. A command and not an env
    // variable: the harness hands every spec's app the same process.env.
    submitMessage('/limits 3 2 20');
    cy.get('.step').should('contain', 'поисков 2');

    // 1. A photo starts T1 / A1: the engine's card shows progress first,
    //    then the same card turns ready. The running state lasts two
    //    progress steps (~0.8 s), long enough for the retry to catch it.
    sendPhoto('найди такой');
    cy.get(SEL.card('A1')).should('have.attr', 'data-status', 'running');
    cy.get(SEL.card('A1')).should('have.attr', 'data-status', 'ready');
    cy.get(SEL.card('A1')).should('have.length', 1);
    cy.get(SEL.chip).should('contain', '→ T1 · Смартфон · A1');
    cy.get('#side-view-title').should('contain', 'T1 · A1');
    cy.get(SEL.tab('A1')).find('[data-result-card]').should('have.length', 20);

    // The pinned registry tab: there after the first search, the last tab,
    // and without the "×" the search's own tab has.
    cy.get(SEL.slotTab)
      .last()
      .should('have.attr', 'data-slot-tab', '__artifacts');
    cy.get('[data-close-slot="art-A1"]').should('exist');
    cy.get(SEL.registryTabClose).should('not.exist');

    // "More 20" is a page of the same artifact: still one card, now 40.
    submitMessage('ещё 20');
    cy.get(SEL.tab('A1')).find('[data-result-card]').should('have.length', 40);
    cy.get(SEL.card('A1')).should('have.length', 1).and('contain', '40');

    // 2. New goods while A1 is chosen: a question with the price on the
    //    button. The paid one starts T2, related to T1, and the agent's
    //    switch flashes the chip.
    chipFlash().then((before) => {
      submitMessage('а теперь чехлы к нему');
      cy.contains('button', 'Новый поиск: чехлы').click();

      cy.get(SEL.card('A2')).should('have.attr', 'data-status', 'ready');
      cy.get(SEL.card('A2')).should('have.length', 1);
      cy.get(SEL.chip).should('contain', '→ T2 · Чехлы · A2');
      cy.get(`${SEL.chip} [data-chip-flash]`)
        .invoke('attr', 'data-chip-flash')
        .should('not.equal', before);
    });

    // The same registry in the pinned tab, still the last one with two
    // search tabs open beside it.
    cy.get(SEL.slotTab)
      .last()
      .should('have.attr', 'data-slot-tab', '__artifacts');
    cy.get(SEL.registryTab).find('[role="tab"]').click();
    cy.get(SEL.pinnedRegistry)
      .should('be.visible')
      .find(SEL.topicSelect('T2'))
      .should('exist');
    cy.get(SEL.registryTabClose).should('not.exist');

    // 3. The registry: two topics, and the search counter at its maximum.
    cy.get(SEL.chipOpen).click();
    cy.get(SEL.registry).should('be.visible');
    cy.get(SEL.registry).find(SEL.topicSelect('T1')).should('exist');
    cy.get(SEL.registry).find(SEL.topicSelect('T2')).should('exist');
    cy.get(SEL.counters)
      .should('contain', '2')
      .find('[data-full]')
      .should('exist');

    // 4. Choosing T1 in the registry moves the chip back and closes it.
    cy.get(SEL.registry).find(SEL.topicSelect('T1')).click();
    cy.get(SEL.registry).should('not.exist');
    cy.get(SEL.chip).should('contain', '→ T1 · Смартфон');

    // 5. A third search: refused before anything is spent, and the fork's
    //    bar offers a new chat.
    submitMessage('найди ночник капибару');
    cy.get('.step').should('contain', 'В этом чате больше не ищем');
    cy.get(SEL.card('A3')).should('not.exist');
    cy.get(SEL.limitBar).should('be.visible');
    cy.get(SEL.limitBarNewChat).should('be.visible');

    // One card per artifact survives a reload: the replay finds the card
    // steps instead of adding second ones.
    cy.reload();
    cy.get(SEL.card('A1')).should('have.length', 1);
    cy.get(SEL.card('A2')).should('have.length', 1);
    cy.get(SEL.anyCard).should('have.length', 2);
    // And the pinned tab with them, still last and still without a "×".
    cy.get(SEL.slotTab)
      .last()
      .should('have.attr', 'data-slot-tab', '__artifacts');
    cy.get(SEL.registryTabClose).should('not.exist');
  });
});
