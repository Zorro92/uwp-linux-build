using Windows.ApplicationModel.Activation;
using Windows.UI.Xaml;

namespace Hello.Xaml;

public sealed partial class App : Application
{
    public App()
    {
        InitializeComponent();
    }

    protected override void OnLaunched(LaunchActivatedEventArgs args)
    {
        Window.Current.Content = new MainPage();
        Window.Current.Activate();
    }
}
