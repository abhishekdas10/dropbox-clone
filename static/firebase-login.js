import { initializeApp } from "https://www.gstatic.com/firebasejs/9.22.2/firebase-app.js";
import {
    getAuth,
    createUserWithEmailAndPassword,
    signInWithEmailAndPassword,
    signOut
} from "https://www.gstatic.com/firebasejs/9.22.2/firebase-auth.js";

const firebaseConfig = {
    apiKey: "AIzaSyA_M6qAezNVvyD64loRXWcJkpl2tjug9Yw",
    authDomain: "dropbox-clone-b028c.firebaseapp.com",
    projectId: "dropbox-clone-b028c",
    storageBucket: "dropbox-clone-b028c.firebasestorage.app",
    messagingSenderId: "5941161666",
    appId: "1:5941161666:web:afdb2e7b33d54dab5f155b"
};

window.addEventListener("load", function () {
    const app = initializeApp(firebaseConfig);
    const auth = getAuth(app);

    updateUI(document.cookie);

    const loginButton = document.getElementById("login");
    const signUpButton = document.getElementById("sign-up");
    const signOutButton = document.getElementById("sign-out");

    if (signUpButton) {
        signUpButton.addEventListener("click", function () {
            const email = document.getElementById("email").value;
            const password = document.getElementById("password").value;

            createUserWithEmailAndPassword(auth, email, password)
                .then(function (userCredential) {
                    const user = userCredential.user;

                    user.getIdToken().then(function (token) {
                        document.cookie = "token=" + token + ";path=/;SameSite=Strict";
                        window.location = "/dashboard";
                    });
                })
                .catch(function (error) {
                    alert(error.message);
                });
        });
    }

    if (loginButton) {
        loginButton.addEventListener("click", function () {
            const email = document.getElementById("email").value;
            const password = document.getElementById("password").value;

            signInWithEmailAndPassword(auth, email, password)
                .then(function (userCredential) {
                    const user = userCredential.user;

                    user.getIdToken().then(function (token) {
                        document.cookie = "token=" + token + ";path=/;SameSite=Strict";
                        window.location = "/dashboard";
                    });
                })
                .catch(function (error) {
                    alert(error.message);
                });
        });
    }

    if (signOutButton) {
        signOutButton.addEventListener("click", function () {
            signOut(auth).then(function () {
                document.cookie = "token=;path=/;SameSite=Strict";
                window.location = "/";
            });
        });
    }
});

function updateUI(cookie) {
    const token = parseCookieToken(cookie);

    const loginBox = document.getElementById("login-box");
    const signOutButton = document.getElementById("sign-out");

    if (token.length > 0) {
        if (loginBox) {
            loginBox.hidden = true;
        }

        if (signOutButton) {
            signOutButton.hidden = false;
        }
    } else {
        if (loginBox) {
            loginBox.hidden = false;
        }

        if (signOutButton) {
            signOutButton.hidden = true;
        }
    }
}

function parseCookieToken(cookie) {
    const strings = cookie.split(";");

    for (let i = 0; i < strings.length; i++) {
        const temp = strings[i].split("=");

        if (temp[0].trim() === "token") {
            return temp[1];
        }
    }

    return "";
}