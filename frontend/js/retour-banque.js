/**
 * Page the bank sends the browser back to (/retour-banque?code=...&state=...), see I-222.
 *
 * The redirect comes from the bank's site, so the session cookie (SameSite=Strict) is not
 * sent and the page cannot call NovaCompte itself. It keeps its own address in this tab's
 * sessionStorage and opens the application page: that navigation starts on this site, the
 * cookie goes with it, and bank-sync.js finishes the connection once NovaCompte is unlocked.
 * When the tab refuses storage, the address stays in the address bar to be pasted by hand.
 */
(function () {
    const RETURN_KEY = "newmoney-bank-return";
    try {
        window.sessionStorage.setItem(RETURN_KEY, window.location.href);
    } catch (error) {
        document.getElementById("retour-banque-message").textContent =
            window.t("Copiez l'adresse de cette page (barre d'adresse du navigateur) et collez-la dans NovaCompte, onglet Banques.");
        return;
    }
    window.location.replace("/");
})();
