import getRouterBasename from '@/lib/router';
import { createBrowserRouter } from 'react-router-dom';

import AppPageRoute from 'pages/AppPage';
import AuthCallback from 'pages/AuthCallback';
import Element from 'pages/Element';
import Env from 'pages/Env';
import Home from 'pages/Home';
import Login from 'pages/Login';
import Thread from 'pages/Thread';

import { AccountRedirect } from '@/components/AccountPage/Layer';

export const router = createBrowserRouter(
  [
    {
      path: '/',
      element: <Home />
    },
    {
      path: '/env',
      element: <Env />
    },
    {
      path: '/thread/:id?',
      element: <Thread />
    },
    {
      path: '/element/:id',
      element: <Element />
    },
    {
      path: '/login',
      element: <Login />
    },
    {
      path: '/login/callback',
      element: <AuthCallback />
    },
    {
      path: '/share/:id',
      element: <Thread />
    },
    {
      // The account is a layer over the page it is opened from (`#account/
      // <section>`, see `lib/accountLayer`). The old address, still in links
      // already sent, opens that layer over the home screen.
      path: '/account/:section?',
      element: <AccountRedirect />
    },
    {
      // The application's own pages (`[[UI.pages]]`), and home for anything
      // that is not one of them.
      path: '*',
      element: <AppPageRoute />
    }
  ],
  { basename: getRouterBasename() }
);
