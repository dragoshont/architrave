workspace "Synthetic resource service" "Issue 88 only; not production design" {
    model {
        user = person "Resource caller"
        system = softwareSystem "Resource service" {
            service = container "Python service" {
                api = component "Resource API"
                store = component "Persistence"
                notifier = component "Notification dispatcher"
            }
            database = container "Resource database" "Resources and durable outbox" "SQLite"
            sink = container "Notification recipient"
        }
        user -> api "Creates resources"
        create = api -> store "Creates idempotent resource and outbox"
        store -> database "Commits transaction"
        notifier -> store "Reads pending events and records attempts"
        published = notifier -> sink "Delivers ResourceCreated asynchronously"
    }
    views {
        systemContext system "Context" {
            include *
            autoLayout lr
        }
        container system "Containers" {
            include *
            autoLayout lr
        }
        component service "Components" {
            include *
            autoLayout lr
        }
    }
}
