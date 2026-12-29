import { submitMessage } from '../../support/testUtils';

describe('Element Sidebar', () => {
  it('shows slots as tabs, switches between them, and survives being hidden', () => {
    // Two slots: a tab strip, and the one the app activated on top.
    cy.get('#side-view-title').should('contain', 'Test title');
    cy.get('#side-view-tabs [role="tab"]').should('have.length', 2);
    cy.get('#side-view-content').find('.inline-image').should('have.length', 1);
    cy.get('#side-view-content').find('.inline-pdf').should('have.length', 1);

    // The other tab's elements are mounted all along, merely hidden: that is
    // what keeps a custom element's state across a switch.
    cy.get('[data-slot-id="notes"]')
      .should('have.attr', 'hidden')
      .then(() => {
        cy.get('[data-slot-id="notes"] .inline-text').should('have.length', 2);
      });

    cy.get('#side-view-tabs [role="tab"]').eq(1).click();
    cy.get('#side-view-title').should('contain', 'Notes');
    cy.get('[data-slot-id="notes"]').should('not.have.attr', 'hidden');
    cy.get('[data-slot-id="notes"] .inline-text')
      .first()
      .should('have.text', 'Here is a side text document');

    // Replacement by identity: same slot, same element id, new content.
    submitMessage('replace');
    cy.get('#side-view-title').should('contain', 'Title changed!');
    cy.get('[data-slot-id="notes"] .inline-text').should('have.length', 1);
    cy.get('[data-slot-id="notes"] .inline-text')
      .first()
      .should('have.text', 'Text changed!');

    // Closing one tab leaves the other alone — the whole point of slots.
    submitMessage('close');
    cy.get('#side-view-tabs').should('not.exist');
    cy.get('#side-view-title').should('contain', 'Test title');
    cy.get('#side-view-content').find('.inline-image').should('have.length', 1);

    // Hiding is not closing: the panel goes, the contents stay, and the
    // handle at the edge of the feed brings them back.
    submitMessage('hide');
    cy.get('#side-view-content').should('not.exist');
    cy.get('#sidebar-handle').click();
    cy.get('#side-view-content').find('.inline-image').should('have.length', 1);
    cy.get('#side-view-title').should('contain', 'Test title');

    // The handle puts the panel away as well, contents intact. The "×" in
    // the header is a different control: it closes the slot.
    cy.get('#sidebar-handle').click();
    cy.get('#side-view-content').should('not.exist');
    cy.get('#sidebar-handle').click();
    cy.get('#side-view-content').find('.inline-pdf').should('have.length', 1);

    // A single slot can still be closed from the UI, from the header.
    cy.get('#side-view-title [data-close-slot]').click();
    cy.get('#side-view-content').should('not.exist');
    // Closed, not hidden: the handle opens an empty panel.
    cy.get('#sidebar-handle').click();
    cy.get('#side-view-content').should('exist');
    cy.get('#side-view-content .inline-image').should('have.length', 0);

    // And `clear()` puts the panel away with the last of its contents — an
    // empty panel on screen is legal only where the user asked for it.
    submitMessage('clear');
    cy.get('#side-view-content', { timeout: 10000 }).should('not.exist');
    cy.get('#side-view-title', { timeout: 10000 }).should('not.exist');
  });

  it('lights the handle when a hidden panel is refilled', () => {
    submitMessage('hide');
    cy.get('#side-view-content').should('not.exist');
    // At rest: there, and quiet.
    cy.get('#sidebar-handle').should('not.have.attr', 'data-hot');

    submitMessage('refresh');
    cy.get('#sidebar-handle').should('have.attr', 'data-hot');
    cy.get('#sidebar-handle [data-handle-dot]').should('exist');

    // Opening it is seeing it: the handle goes quiet, and the refilled tab
    // says it changed while the user was looking at another.
    cy.get('#sidebar-handle').click();
    cy.get('#sidebar-handle').should('not.have.attr', 'data-hot');
    cy.get('#side-view-tabs [data-new]').should('contain', 'Notes');

    // Hidden again, nothing new: quiet.
    cy.get('#sidebar-handle').click();
    cy.get('#side-view-content').should('not.exist');
    cy.get('#sidebar-handle').should('not.have.attr', 'data-hot');
  });

  it('goes back to the previous tab', () => {
    cy.get('#side-view-back').should('be.disabled');
    cy.get('#side-view-tabs [data-state="inactive"]').first().click();
    cy.get('#side-view-back').click();
    cy.get('#side-view-back').should('be.disabled');
    cy.get('#side-view-content').should('be.visible');
  });

  it('sits above the composer on a phone, and lights up there too', () => {
    // A phone keeps a raised panel off the screen, so the slots
    // `on_chat_start` filled are behind the handle from the start -- and
    // that first frame is a baseline, not news.
    cy.viewport('iphone-x');
    cy.reload();
    cy.get('#sidebar-handle').should('be.visible');
    cy.get('#sidebar-handle').should('not.have.attr', 'data-hot');

    submitMessage('refresh');
    cy.get('#sidebar-handle').should('have.attr', 'data-hot');
    cy.get('#sidebar-handle').click();
    cy.get('#side-view-content').should('be.visible');
  });

  it('opens in place, without throwing the layout to the left', () => {
    // The panel slides in from off the right edge; focusing it on the way
    // in once scrolled the panel group to it, and the whole layout jumped
    // a panel's width to the left before sliding back. Sampled frame by
    // frame, because the end state is the same either way.
    submitMessage('hide');
    cy.get('#side-view-content').should('not.exist');
    cy.window().then((win) => {
      const offsets: number[] = [];
      const sample = () => {
        const group =
          win.document.querySelector<HTMLElement>('[data-panel-group]')!;
        offsets.push(group.scrollLeft);
        if (offsets.length < 40) win.requestAnimationFrame(sample);
      };
      win.document.querySelector<HTMLElement>('#sidebar-handle')!.click();
      sample();
      cy.wrap(offsets).should('have.length', 40);
      cy.then(() => expect(Math.max(...offsets)).to.be.lessThan(1));
    });
    cy.get('#side-view-content').should('be.visible');
  });
});
