import getRouterBasename from '@/lib/router';
import { createBrowserRouter } from 'react-router-dom';

import Account from 'pages/Account';
import AppPageRoute from 'pages/AppPage';
import AuthCallback from 'pages/AuthCallback';
import Element from 'pages/Element';
import Env from 'pages/Env';
import Home from 'pages/Home';
import Login from 'pages/Login';
import Thread from 'pages/Thread';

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
      // The account is pages of the app: the header and the left panel stay,
      // the section's group fills the work area.
      path: '/account/:section?',
      element: <Account />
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
