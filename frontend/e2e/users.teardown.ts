import { test as teardown } from "@playwright/test";
import { ROLES, deleteUser, testUser } from "./users";

teardown("delete the Clerk users", async () => {
  for (const role of ROLES) {
    const user = testUser(role);
    if (user) await deleteUser(user);
  }
});
